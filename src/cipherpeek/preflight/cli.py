"""`cipherpeek preflight` (`make preflight`): run one profile's checks and print PASS/FAIL.

Profiles follow the fallback ladder (DEMO_RUNBOOK §4): `live` (rungs A/A′), `replay` (rung B,
Docker without internet), `host` (rung C, no Docker). A JSON copy of every run goes to
`logs/preflight/` (gitignored): it is a health check, not a result.
"""

import asyncio
import contextlib
import inspect
import json
import shutil
import subprocess
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Annotated, Any
from urllib.parse import urlparse

import httpx
import typer
import websockets

from cipherpeek.common.paths import data_dir, repo_root, resolve
from cipherpeek.common.provenance import git_sha, run_id, utc_now, write_json
from cipherpeek.preflight import checks as C
from cipherpeek.preflight.config import PROFILES, LoadSpec, PreflightConfig, load_preflight_config

POLL_S = 0.1
HTTP_TIMEOUT_S = 10
MARK = {"PASS": "PASS", "WARN": "WARN", "FAIL": "FAIL", "SKIP": "skip"}


def run(cmd: list[str], timeout: float) -> tuple[int, str, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    except FileNotFoundError:
        return 127, "", f"{cmd[0]}: not found"
    except subprocess.TimeoutExpired:
        return 124, "", f"timed out after {timeout:g} s"
    return p.returncode, p.stdout, p.stderr


class Feed:
    """The console's UI WebSocket: the latest status, plus every other message to watchers."""

    def __init__(self, ws: Any) -> None:
        self.ws = ws
        self.snapshot: dict[str, Any] | None = None
        self.status: dict[str, Any] = {}
        self.watchers: list[Callable[[dict[str, Any]], None]] = []
        self.task: asyncio.Task[None] | None = None

    async def pump(self) -> None:
        async for text in self.ws:
            msg = json.loads(text)
            kind = msg.get("type")
            if kind == "packets":
                continue
            if kind == "snapshot":
                self.snapshot, self.status = msg, msg.get("status") or {}
            elif kind == "status":
                self.status = msg
            for w in list(self.watchers):
                w(msg)

    async def until(self, cond: Callable[[], bool], timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if cond():
                return True
            if self.task is not None and self.task.done():
                raise RuntimeError("the console closed its WebSocket")
            await asyncio.sleep(POLL_S)
        return cond()

    # views of the latest status
    def client(self) -> dict[str, Any]:
        return self.status.get("client") or {}

    def active(self) -> dict[str, Any]:
        return (self.status.get("models") or {}).get("active") or {}

    def observer_source(self) -> str | None:
        return (self.status.get("observer") or {}).get("source")


class Preflight:
    def __init__(self, cfg: PreflightConfig, profile: str, echo: Callable[[str], None]) -> None:
        from cipherpeek.collector.config import load_collector_config
        from cipherpeek.console.config import load_console_config
        from cipherpeek.models.registry import load_live_config

        self.cfg, self.profile, self.echo = cfg, profile, echo
        self.console = load_console_config()
        self.collector = load_collector_config()
        self.live = load_live_config()
        svc = self.console.service
        self.console_url = f"http://{svc.host}:{svc.port}"
        self.ws_url = f"ws://{svc.host}:{svc.port}/ws"
        self.checks: list[C.Check] = []
        self.compose = ["docker", "compose", "-f", str(resolve(cfg.compose.file))]

    # --- plumbing ---------------------------------------------------------------------------

    async def step(self, name: str, fn: Callable[[], Any]) -> C.Check:
        t0 = time.monotonic()
        try:
            out = fn()
            check = await out if inspect.isawaitable(out) else out
        except Exception as exc:  # noqa: BLE001 - any failure is this check's FAIL, not a crash
            check = C.failed(name, f"{type(exc).__name__}: {exc}"[:300])
        check.seconds = round(time.monotonic() - t0, 2)
        self.checks.append(check)
        self.echo(
            f"  {MARK[check.status]:4}  {check.name:<10} {check.detail}  ({check.seconds:.1f} s)"
        )
        return check

    def skip(self, name: str, why: str) -> None:
        check = C.Check(name, "SKIP", why)
        self.checks.append(check)
        self.echo(f"  {MARK['SKIP']:4}  {name:<10} {why}")

    def get(self, base: str, path: str) -> dict[str, Any]:
        r = httpx.get(base + path, timeout=self.console.endpoints.http_timeout_s)
        r.raise_for_status()
        return r.json()

    def ok(self, name: str) -> bool:
        return any(c.name == name and c.status in ("PASS", "WARN") for c in self.checks)

    # --- host and Docker --------------------------------------------------------------------

    def check_power(self) -> C.Check:
        if shutil.which("pmset") is None:
            return C.eval_power(None)
        return C.eval_power(run(["pmset", "-g", "batt"], 5)[1])

    def check_disk(self) -> C.Check:
        return C.eval_disk(shutil.disk_usage(data_dir().parent).free, self.cfg.disk.min_free_gb)

    def check_docker(self) -> C.Check:
        rc, out, err = run(
            ["docker", "info", "--format", "{{.ServerVersion}}"], self.cfg.compose.timeout_s
        )
        if rc != 0:
            return C.failed(
                "docker",
                f"Docker isn't running ({(err or out).strip()[:120]}): open "
                "Docker Desktop and wait for 'Engine running'",
            )
        return C.passed("docker", f"Docker engine {out.strip()} running")

    def check_compose(self) -> C.Check:
        rc, out, err = run([*self.compose, "ps", "--format", "json"], self.cfg.compose.timeout_s)
        if rc != 0:
            return C.failed("compose", f"docker compose ps failed: {err.strip()[:200]}")
        return C.eval_compose(C.parse_compose_ps(out), self.cfg.compose.services)

    def check_tunnel(self) -> C.Check:
        status = self.get(self.console.endpoints.client_api, "/status")
        return C.eval_tunnel(status, C.aware_tags(self.live.models))

    def check_capture(self) -> C.Check:
        cap, problems, ifaces = self.cfg.capture, [], {}
        for end in cap.ends:
            rc, out, err = run(
                [*self.compose, "exec", "-T", end, "sh", "-c", C.IFACE_SCRIPT],
                self.cfg.compose.timeout_s,
            )
            if rc != 0:
                problems.append(f"{end}: can't inspect its interface ({err.strip()[:120]})")
                continue
            report = C.parse_iface_report(out)
            ifaces[end] = report.get("iface")
            problems += C.eval_iface(end, report, cap.mtu, cap.offloads_off)
        obs = self.get(self.console.endpoints.observer_api, "/status")
        problems += C.eval_observer_capture(obs, ifaces.get("client"))
        if problems:
            return C.failed("capture", "; ".join(problems))
        ends = " + ".join(f"{e} {i}" for e, i in ifaces.items())
        return C.passed(
            "capture",
            f"{ends}: MTU {cap.mtu}, TSO/GSO/GRO off · observer capturing "
            f"{obs.get('iface')} live, 0 queue drops",
        )

    def check_host_observer(self) -> C.Check:
        try:
            obs = self.get(self.console.endpoints.observer_api, "/status")
        except httpx.HTTPError as exc:
            return C.failed(
                "observer",
                f"no observer on {self.console.endpoints.observer_api} "
                f"({type(exc).__name__}): start the host-only replay first",
            )
        if obs.get("source") != "replay":
            return C.failed(
                "observer",
                f"the observer's source is {obs.get('source')}, expected "
                "replay (host-only: `make replay-host`)",
            )
        return C.passed("observer", "host-only observer up, source replay (no capture)")

    def check_egress(self) -> C.Check:
        socks = urlparse(self.collector.endpoints.socks_proxy)
        e = self.cfg.egress
        rc, out, err = run(
            [
                "curl",
                "-sS",
                "-o",
                "/dev/null",
                "-w",
                "%{http_code}",
                "--max-time",
                f"{e.timeout_s:g}",
                "--socks5-hostname",
                f"{socks.hostname}:{socks.port}",
                e.url,
            ],
            e.timeout_s + 5,
        )
        code = out.strip()
        if rc != 0 or not code.startswith(("2", "3")):
            return C.failed(
                "egress",
                f"no page through the tunnel (curl rc {rc}, HTTP {code or '-'}"
                f", {err.strip()[:120]}): check the uplink (Wi-Fi / hotspot)",
            )
        return C.passed("egress", f"{e.url} through the tunnel: HTTP {code}")

    def check_models(self) -> C.Check:
        return C.eval_models(
            self.get(self.console.endpoints.observer_api, "/models"), self.live.models
        )

    def check_results(self) -> C.Check:
        missing = [p for p in self.cfg.results.required if not resolve(p).exists()]
        if missing:
            return C.Check(
                "results",
                "WARN",
                f"missing {', '.join(missing)} (`make eval`): the results view / TO gauge show '—'",
            )
        return C.passed("results", f"{len(self.cfg.results.required)} files the dashboard reads")

    def check_playlists(self) -> C.Check:
        pdir = resolve(self.console.service.playlist_dir)
        found, problems = {}, []
        for name in self.cfg.playlists.required:
            path = pdir / f"{name}.json"
            try:
                items = json.loads(path.read_text(encoding="utf-8")).get("items") or []
            except (OSError, ValueError) as exc:
                problems.append(f"{name}: {type(exc).__name__}")
                continue
            missing = [i for i in items if not (data_dir() / i).exists()]
            if not items or missing:
                problems.append(f"{name}: {len(missing)} of {len(items)} traces missing")
            else:
                found[name] = len(items)
        if problems:
            hint = " (build them: see DEMO_RUNBOOK §4)"
            status = "WARN" if self.profile == "live" else "FAIL"
            return C.Check("playlists", status, "; ".join(problems) + hint)
        return C.passed("playlists", ", ".join(f"{k} ({v} traces)" for k, v in found.items()))

    # --- through the console ----------------------------------------------------------------

    @contextlib.asynccontextmanager
    async def feed(self) -> AsyncIterator[Feed]:
        async with websockets.connect(self.ws_url, max_size=None, open_timeout=5) as ws:
            feed = Feed(ws)
            feed.task = asyncio.create_task(feed.pump())
            try:
                yield feed
            finally:
                feed.task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await feed.task

    async def check_console(self, feed: Feed, http: httpx.AsyncClient) -> C.Check:
        page = (await http.get("/")).text
        problems = ["the UI isn't built (`make web`)"] if "isn't built yet" in page else []
        if not await feed.until(lambda: feed.snapshot is not None, self.cfg.console.ws_timeout_s):
            return C.failed("console", "no snapshot on the UI WebSocket")
        need = ["observer", "capture", "models"]
        if self.profile != "host":
            need = ["client", "exit", *need]
        problems += C.eval_console_snapshot(feed.snapshot or {}, need)
        if problems:
            return C.failed("console", "; ".join(problems))
        return C.passed(
            "console",
            f"{self.console_url} up, UI built, WebSocket live, health bar ok ({', '.join(need)})",
        )

    async def switch(
        self, feed: Feed, http: httpx.AsyncClient, mode: int, attacker: str
    ) -> str | None:
        """Mode + attacker as the dashboard sets them; None when both took effect, else why not."""
        algo, timeout = self.cfg.test_loads.algo, self.cfg.test_loads.switch_timeout_s
        r = await http.post("/api/mode", json={"mode": mode})
        if r.status_code != 200:
            return f"mode {mode} refused: HTTP {r.status_code} {r.text[:160]}"

        def synced() -> bool:
            c = feed.client()
            return c.get("mode") == mode and c.get("mode_exit") == mode and bool(c.get("synced"))

        if not await feed.until(synced, timeout):
            return f"the ends did not both reach mode {mode} within {timeout:g} s"
        r = await http.post("/api/attacker", json={"attacker": attacker, "algo": algo})
        if r.status_code != 200:
            return f"attacker {attacker} refused: HTTP {r.status_code} {r.text[:160]}"
        tag = "m0" if attacker == "baseline" else feed.client().get("mode_tag")
        want = {"mode_tag": tag, "attacker": attacker, "algo": algo}
        if not await feed.until(lambda: feed.active() == want, timeout):
            return f"model {tag}/{attacker}/{algo} not active within {timeout:g} s"
        return None

    async def test_load(self, feed: Feed, http: httpx.AsyncClient, spec: LoadSpec) -> C.Check:
        tl, name = self.cfg.test_loads, f"load m{spec.mode}"
        problem = await self.switch(feed, http, spec.mode, spec.attacker)
        if problem:
            return C.failed(name, problem)
        active = dict(feed.active())
        t0 = time.monotonic()
        r = await http.post("/api/visit", json={"site_id": tl.site})
        if r.status_code != 202:
            return C.failed(name, f"visit refused: HTTP {r.status_code} {r.text[:160]}")
        watch = C.VisitWatch(r.json()["visit_id"])
        feed.watchers.append(watch.feed)
        marks: dict[str, float] = {}

        def complete() -> bool:
            now = time.monotonic()
            if watch.final() is not None:
                marks.setdefault("final", now)
            if watch.finished:
                marks.setdefault("done", now)
            if "done" not in marks:
                return False
            return "final" in marks or now - marks["done"] > tl.final_grace_s

        try:
            await feed.until(complete, spec.timeout_s)
        finally:
            feed.watchers.remove(watch.feed)
        pred = watch.final()
        label = f"{active.get('mode_tag')}/{active.get('attacker')}/{active.get('algo')}"
        if watch.stage == "error" or (watch.error and pred is None):
            return C.failed(name, f"visit to {tl.site} failed: {watch.error}")
        if pred is None:
            state = "visit still running" if not watch.finished else "no final verdict"
            return C.failed(name, f"{state} after {time.monotonic() - t0:.0f} s ({label})")
        after = marks["final"] - t0
        return C.passed(
            name,
            f"mode {spec.mode} · {label}: {C.describe_prediction(pred, tl.site)} · final "
            f"{after:.1f} s after the click · inference {float(pred.get('latency_ms', 0)):.0f} ms",
            final_after_s=round(after, 2),
            model_id=pred.get("model_id"),
            unknown=bool(pred.get("unknown")),
            top1=(pred.get("top3") or [{}])[0].get("label"),
        )

    async def reset(self, feed: Feed, http: httpx.AsyncClient) -> C.Check:
        rs = self.cfg.test_loads.reset
        problem = await self.switch(feed, http, rs.mode, rs.attacker)
        if problem:
            return C.failed("reset", problem)
        return C.passed(
            "reset",
            f"left in mode {rs.mode}, attacker {rs.attacker}, "
            f"{self.cfg.test_loads.algo} (the Act 1 starting point)",
        )

    async def replay_check(self, feed: Feed, http: httpx.AsyncClient) -> C.Check:
        pl = self.cfg.playlists
        truths: dict[int, str] = {}
        got: dict[str, Any] = {}

        def watch(msg: dict[str, Any]) -> None:
            if msg.get("source") != "replay":
                return
            if msg.get("type") == "truth":
                truths[int(msg["seg_id"])] = str(msg.get("label"))
            elif msg.get("type") == "prediction" and msg.get("stage") == "final":
                got.setdefault("pred", msg)

        feed.watchers.append(watch)
        t0 = time.monotonic()
        try:
            r = await http.post(
                "/api/source", json={"kind": "replay", "playlist": pl.check, "speed": pl.speed}
            )
            if r.status_code != 200:
                return C.failed("replay", f"replay refused: HTTP {r.status_code} {r.text[:160]}")
            await feed.until(lambda: "pred" in got, pl.timeout_s)
        finally:
            feed.watchers.remove(watch)
        pred = got.get("pred")
        if pred is None:
            return C.failed("replay", f"no replayed final verdict within {pl.timeout_s:g} s")
        detail = (
            f"{pl.check} ×{pl.speed:g}: REPLAY final "
            f"{C.describe_prediction(pred, truths.get(int(pred['seg_id'])))} after "
            f"{time.monotonic() - t0:.1f} s ({pred.get('mode_tag')}/{pred.get('attacker')})"
        )
        if self.profile == "replay":  # rung B: leave the observer on live capture again
            r = await http.post("/api/source", json={"kind": "live"})
            back = r.status_code == 200 and await feed.until(
                lambda: feed.observer_source() == "live", self.cfg.test_loads.switch_timeout_s
            )
            if not back:
                return C.failed("replay", detail + " · could not switch back to live")
            detail += " · back to live"
        return C.passed("replay", detail)

    # --- the profile ------------------------------------------------------------------------

    async def run(self) -> list[C.Check]:
        p = self.profile
        await self.step("power", self.check_power)
        await self.step("disk", self.check_disk)
        if p == "host":
            await self.step("observer", self.check_host_observer)
        else:
            await self.step("docker", self.check_docker)
            await self.step("compose", self.check_compose)
            await self.step("tunnel", self.check_tunnel)
            await self.step("capture", self.check_capture)
        if p == "live":
            await self.step("egress", self.check_egress)
        await self.step("models", self.check_models)
        await self.step("results", self.check_results)
        await self.step("playlists", self.check_playlists)
        try:
            async with (
                self.feed() as feed,
                httpx.AsyncClient(base_url=self.console_url, timeout=HTTP_TIMEOUT_S) as http,
            ):
                await self.console_stage(feed, http)
        except (OSError, websockets.exceptions.WebSocketException) as exc:
            why = (
                f"no console at {self.console_url} ({type(exc).__name__}): "
                "`uv run cipherpeek console serve`"
            )
            await self.step("console", lambda: C.failed("console", why))
        return self.checks

    async def console_stage(self, feed: Feed, http: httpx.AsyncClient) -> None:
        console = await self.step("console", lambda: self.check_console(feed, http))
        if console.status == "FAIL":
            self.skip("demo", "skipped: the console isn't ready")
            return
        if self.profile != "live":
            await self.step("replay", lambda: self.replay_check(feed, http))
            return
        needed = ("tunnel", "capture", "egress", "models")
        if not all(self.ok(n) for n in needed):
            self.skip("loads", f"skipped: needs {', '.join(needed)} to pass")
            return
        for spec in self.cfg.test_loads.modes:
            await self.step(f"load m{spec.mode}", self._bind(self.test_load, feed, http, spec))
        await self.step("reset", lambda: self.reset(feed, http))

    @staticmethod
    def _bind(
        fn: Callable[..., Awaitable[C.Check]], *args: Any
    ) -> Callable[[], Awaitable[C.Check]]:
        return lambda: fn(*args)


def preflight_command(
    profile: Annotated[
        str, typer.Option(help="live (rungs A/A′) · replay (rung B) · host (rung C)")
    ] = "live",
    site: Annotated[str | None, typer.Option(help="site of the test loads (live profile)")] = None,
) -> None:
    """Is the demo ready? Checks the stack, the console and one load per mode (or one replay)."""
    if profile not in PROFILES:
        raise typer.BadParameter(f"profile must be one of {', '.join(PROFILES)}")
    cfg = load_preflight_config()
    if site:
        cfg = cfg.model_copy(
            update={"test_loads": cfg.test_loads.model_copy(update={"site": site})}
        )
    t0 = time.monotonic()
    typer.echo(f"CipherPeek preflight · profile {profile} · {utc_now()}")
    pf = Preflight(cfg, profile, typer.echo)
    checks = asyncio.run(pf.run())
    ok, verdict = C.summary(checks)
    took = time.monotonic() - t0
    out = repo_root() / "logs" / "preflight" / f"{run_id()}-{profile}.json"
    write_json(
        out,
        {
            "profile": profile,
            "created_at": utc_now(),
            "git_sha": git_sha(),
            "ok": ok,
            "verdict": verdict,
            "seconds": round(took, 1),
            "checks": [c.as_dict() for c in checks],
        },
    )
    log_path = out.relative_to(repo_root())
    typer.echo(f"\nPREFLIGHT {verdict}  ({len(checks)} checks, {took:.0f} s) · log {log_path}")
    raise typer.Exit(0 if ok else 1)
