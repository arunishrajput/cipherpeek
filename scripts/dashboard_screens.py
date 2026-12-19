"""Task 6.5: screenshots of every dashboard state → docs/screenshots/p6-<state>-<W>x<H>.png.

Needs the stack (`make up`), internet (two real visits) and a built UI (`make web`). The script
starts its own fresh console on --port (so the idle state really is idle) and, for the
"component disconnected" state, a second console whose observer and exit endpoints point at
dead ports. Visits are started by clicking the dashboard's own buttons, so the demo path is the
one exercised. Every page's browser console is watched; any error or warning fails the run.

  uv run python scripts/dashboard_screens.py [--background-site w3c] [--playlist p5-host-replay]
  uv run python scripts/dashboard_screens.py --act1 github,rust,debian   # task 6.6 rehearsal
  uv run python scripts/dashboard_screens.py --act2 github,python         # task 7.10 rehearsal
  uv run python scripts/dashboard_screens.py --act3 github,python         # task 9.8 rehearsal
  uv run python scripts/dashboard_screens.py --kiosk github,python        # task 11.5 rehearsal

`--act1` is the Act 1 rehearsal instead: each site is picked in the site picker, the time from
the click to the early and final guesses is read off the dashboard (DOM polled every 0.15 s),
and a screenshot is kept per verdict → results/phase6/act1_rehearsal.json (LIVE, small n).

`--act2` is the Act 2 rehearsal: the dashboard's own buttons switch the tunnel to Mode 1 with
the baseline attacker (2a), the sites are picked as in Act 1, then the attacker is switched to
defense-aware and the same sites are picked again (2b); nothing is restarted. Verdicts, gauges
and screenshots (docs/screenshots/p7-act2*) → results/phase7/act2_rehearsal.json. The tunnel and
attacker are switched back to Mode 0 / baseline at the end.

`--act3` is the full show in one sitting (task 9.8), nothing restarted: Act 1 (Mode 0, baseline),
Act 2 (Mode 1: baseline, then defense-aware) and Act 3 (Mode 2 at the primary point: the baseline
attacker, then the defense-aware one retrained on Mode 2), the same sites in each, all through the
dashboard's buttons. Verdicts, gauges, the operator's Mode 2 line and screenshots
(docs/screenshots/p9-*) → results/phase9/act3_rehearsal.json.

`--kiosk` (P11) is the show the way the runbook runs it: every act through the **Act** row
(configs/demo.yaml order), the sites picked in the site picker for each, then **Reset
demo**, which must leave Mode 0, the baseline attacker and an empty dashboard. Per act: seconds
from the act click to the state taking effect, then the timed visits →
results/phase11/kiosk_rehearsal.json + docs/screenshots/p11-kiosk-*.

`--results` (P10, no stack needed): the results view only. It checks that every figure listed in
results/index.json is shown and loads, and keeps docs/screenshots/results-*.

`--replay [act1,act2a,...]` (no Docker, no internet): starts a host-only observer (fallback rung
C, port 7002 must be free), clicks the acts of configs/demo.yaml and keeps the first replayed
verdict of each → docs/screenshots/replay-<act>-1920x1080.png. These are the committed screenshots;
the other modes write theirs when run. Needs the act playlists (`make playlists`).

Headed Chromium windows (the demo browser) open on the Mac's screen during the visits.
"""

import argparse
import contextlib
import json
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path

import yaml
from playwright.sync_api import Page, sync_playwright

from cipherpeek.common.provenance import git_sha, utc_now, write_json

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "screenshots"
SIZES = {"big": (1920, 1080), "small": (1366, 768)}
DEAD = "http://127.0.0.1:9"  # discard port: nothing listens


@contextlib.contextmanager
def console(port: int, config: Path | None = None) -> Iterator[str]:
    cmd = ["uv", "run", "cipherpeek", "console", "serve", "--port", str(port)]
    if config:
        cmd += ["--config", str(config)]
    proc = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}/"
    try:
        import urllib.request

        for _ in range(60):
            with contextlib.suppress(OSError):
                urllib.request.urlopen(url + "api/state", timeout=1)
                break
            time.sleep(0.5)
        else:
            raise RuntimeError(f"console on :{port} did not start")
        yield url
    finally:
        proc.terminate()
        proc.wait(10)


@contextlib.contextmanager
def host_observer(playlist: str) -> Iterator[None]:
    """Fallback rung C: the observer on the host, replaying a playlist (`make replay-host`)."""
    path = f"data/playlists/{playlist}.json"
    cmd = ["uv", "run", "cipherpeek", "observer", "serve", "--source", "replay", "--playlist", path]
    proc = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        yield
    finally:
        proc.terminate()
        proc.wait(10)


class Shots:
    def __init__(self, browser, url: str, prefix: str = "p6-") -> None:
        self.prefix = prefix
        self.errors: list[str] = []
        self.pages: dict[str, Page] = {}
        for name, (w, h) in SIZES.items():
            p = browser.new_page(viewport={"width": w, "height": h})
            p.on("console", lambda m, n=name: self._console(n, m))
            p.on("pageerror", lambda e, n=name: self.errors.append(f"{n}: pageerror {e}"))
            p.goto(url)
            self.pages[name] = p
        time.sleep(2.5)  # snapshot + a few status messages

    def _console(self, name: str, m) -> None:  # noqa: ANN001
        if m.type in ("error", "warning"):
            self.errors.append(f"{name}: {m.type} {m.text}")

    @property
    def big(self) -> Page:
        return self.pages["big"]

    def shoot(self, state: str, sizes: tuple[str, ...] = ("big", "small")) -> None:
        for name in sizes:
            w, h = SIZES[name]
            path = OUT / f"{self.prefix}{state}-{w}x{h}.png"
            self.pages[name].screenshot(path=path)
            print(f"  {path.relative_to(ROOT)}")

    def close(self) -> None:
        for p in self.pages.values():
            p.close()


def wait_for(page: Page, check, timeout_s: float, what: str) -> None:  # noqa: ANN001
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        if check(page):
            return
        time.sleep(0.15)
    raise TimeoutError(f"timed out waiting for {what}")


def visit_done(p: Page) -> bool:
    line = p.locator(".visit-line").inner_text().lower()
    return "done" in line or "failed" in line


def visit_of(p: Page, site: str) -> bool:
    return p.locator(".visit-line").inner_text().strip().startswith(site)


def final_for(p: Page, site: str) -> bool:
    """The verdict panel shows a FINAL guess whose ground truth is this visit's site."""
    if not p.locator(".stage-final").count() or not p.locator(".truth").count():
        return False
    return f"opened {site}" in p.locator(".truth").inner_text()


def guess_for(p: Page, site: str) -> bool:
    """A guess (early or final) on the load of this visit's site is on screen."""
    if p.locator(".reading").count() or not p.locator(".stage-early, .stage-final").count():
        return False
    return p.locator(".truth").count() > 0 and f"opened {site}" in p.locator(".truth").inner_text()


def replayed_final(p: Page) -> bool:
    if not p.locator(".stage-final").count() or not p.locator(".truth").count():
        return False
    return "replayed" in p.locator(".truth").inner_text().lower()


def load_started(p: Page) -> bool:
    return p.locator(".reading, .stage-early").count() > 0


def wait_quiet(p: Page, timeout_s: float = 60) -> None:
    wait_for(p, lambda q: q.locator(".wave-quiet").is_visible(), timeout_s, "a quiet waveform")


def demo_visit(s: Shots, site: str, mid_state: str | None, final_state: str) -> str:
    p = s.big
    if p.get_by_role("button", name=site, exact=True).count():
        p.get_by_role("button", name=site, exact=True).click()
    else:
        p.get_by_label("Not in the training set:").select_option(site)
        p.get_by_role("button", name="Open", exact=True).click()
    wait_for(p, lambda q: visit_of(q, site) and not visit_done(q), 30, f"the {site} visit to start")
    if mid_state:
        wait_for(p, lambda q: q.locator(".reading, .stage-early").count() > 0, 90, "a page load")
        time.sleep(0.6)
        s.shoot(mid_state, ("big",))
    wait_for(p, visit_done, 120, "the visit to finish")
    wait_for(p, lambda q: final_for(q, site), 20, f"the final guess on the {site} load")
    time.sleep(1.0)
    s.shoot(final_state)
    return p.locator(".verdict").inner_text().splitlines()[1:4]


POLL_S = 0.15


def state(url: str) -> dict:
    import urllib.request

    with urllib.request.urlopen(url + "api/state", timeout=5) as r:
        return json.loads(r.read())


def verdict(p: Page) -> dict:
    unknown = p.locator(".name-unknown").count() > 0
    label = None if unknown else p.locator(".name span").inner_text().strip().lower()
    conf = None if unknown else p.locator(".name em").inner_text().strip()
    truth = p.locator(".truth").inner_text() if p.locator(".truth").count() else ""
    ok = p.locator(".truth .truth-ok").count() > 0
    bad = p.locator(".truth .truth-bad").count() > 0
    return {
        "unknown": unknown,
        "label": label,
        "confidence": conf,
        "truth_check": "match" if ok else ("miss" if bad else None),
        "truth_text": " ".join(truth.split()),
    }


def timed_visit(s: Shots, url: str, site: str, shot: str, settle_s: float = 0.8) -> dict:
    """Pick `site` in the site picker; time the early/final guesses; screenshot the verdict."""
    p = s.big
    wait_quiet(p)
    t0 = time.time()
    p.get_by_role("button", name=site, exact=True).click()
    wait_for(p, lambda q, x=site: visit_of(q, x) and not visit_done(q), 30, f"{site} to start")
    t_early = t_final = None
    while time.time() - t0 < 120:
        if t_early is None and guess_for(p, site):
            t_early = time.time() - t0
        if final_for(p, site):
            t_final = time.time() - t0
            break
        time.sleep(POLL_S)
    wait_for(p, visit_done, 60, "the visit to finish")
    time.sleep(settle_s)
    s.shoot(shot, ("big",))
    st = state(url)["status"]
    v = st.get("visit") or {}
    rec = {
        "site_id": site,
        "click_to_early_s": _r(t_early),
        "click_to_final_s": _r(t_final),
        "final": verdict(p) if t_final else None,
        "page_load_ms": v.get("page_load_ms"),
        "nav_error": v.get("nav_error"),
        "tunnel_mode": v.get("mode"),
        "model": (st.get("observer") or {}).get("model"),
        "screenshot": f"docs/screenshots/{s.prefix}{shot}-1920x1080.png",
    }
    print(
        f"  {site}: early after {rec['click_to_early_s']} s, final after "
        f"{rec['click_to_final_s']} s -> {rec['final']}"
    )
    return rec


def act1(s: Shots, url: str, sites: list[str]) -> dict:
    visits = [timed_visit(s, url, site, f"act1-{i}-{site}") for i, site in enumerate(sites, 1)]
    return {
        "provenance": {
            "experiment": "phase6-act1-rehearsal",
            "label": "LIVE",
            "created_at": utc_now(),
            "git_sha": git_sha(),
            "n_visits": len(visits),
        },
        "what": "Act 1 rehearsal from the dashboard (task 6.6): each site picked in the site "
        "picker; seconds from the click to the early and final guesses as shown on the "
        "dashboard (DOM polled every 0.15 s, so ±0.15 s). Small n: rehearsal evidence, "
        "not an accuracy metric (see results/phase5/live_e2e_m0.json)",
        "visits": visits,
    }


def pick(p: Page, group: str, name: str, ok, what: str) -> None:  # noqa: ANN001
    """Click a control-strip button (radio) and wait until the state confirms it."""
    p.get_by_role("radiogroup", name=group).get_by_role("radio", name=name, exact=True).click()
    wait_for(p, ok, 20, what)


def gauges(url: str) -> dict:
    g = state(url)["status"]["gauges"]
    return {
        "bo": g["bo"]["value"],
        "to": g["to"]["value"],
        "shaping_delay_ms": g["to"]["shaping_delay_ms"],
        "shaping_delay_mean_ms": g["to"].get("shaping_delay_mean_ms"),
        "baseline_ms": g["to"]["baseline_ms"],
    }


def operator_mode2(url: str) -> dict | None:
    """The operator's Mode 2 line (client and exit views of the current load), Mode 2 only."""
    st = state(url)["status"]
    c = ((st.get("client") or {}).get("mode2") or {}).get("current")
    e = ((st.get("exit") or {}).get("mode2") or {}).get("current")
    if not c:
        return None
    keep = ("load", "template", "routed", "cells", "max_delay_ms")
    return {"client": {k: c.get(k) for k in keep}, "exit": {k: (e or {}).get(k) for k in keep}}


def act3(s: Shots, url: str, sites: list[str]) -> dict:
    """Acts 1 → 2 → 3 in one sitting, nothing restarted (task 9.8)."""
    p = s.big
    client = lambda: state(url)["status"]["client"] or {}  # noqa: E731
    model = lambda: (state(url)["status"]["observer"] or {}).get("model") or {}  # noqa: E731
    visits: list[dict] = []

    def attacker(name: str, label: str) -> None:
        tag = client().get("mode_tag")
        want = (
            (lambda m: m.get("attacker") == "baseline")
            if name == "baseline"
            else (lambda m: m.get("attacker") == "aware" and m.get("mode_tag") == tag)
        )
        pick(p, "Attacker", label, lambda _: want(model()), f"the {name} attacker")

    def mode(n: int, label: str) -> str:
        pick(
            p,
            "Tunnel mode",
            label,
            lambda _: client().get("mode") == n and client().get("synced"),
            f"Mode {n} at both ends",
        )
        return client()["mode_tag"]

    def run(phase: str) -> None:
        for i, site in enumerate(sites, 1):
            rec = timed_visit(s, url, site, f"act{phase}-{i}-{site}", settle_s=4.0)
            rec |= {"phase": phase, "gauges": gauges(url), "mode2": operator_mode2(url)}
            visits.append(rec)

    attacker("baseline", "Baseline")
    tags = {"1": mode(0, "0 · Off")}
    print("Act 1: Mode 0, baseline")
    run("1")
    tags["2"] = mode(1, "1 · Padding")
    print(f"Act 2a: {tags['2']}, baseline")
    run("2a")
    attacker("aware", "Defense-aware")
    print(f"Act 2b: {tags['2']}, defense-aware")
    run("2b")
    attacker("baseline", "Baseline")
    tags["3"] = mode(2, "2 · Morphing")
    print(f"Act 3a: {tags['3']}, baseline")
    run("3a")
    attacker("aware", "Defense-aware")
    print(f"Act 3b: {tags['3']}, defense-aware")
    run("3b")
    s.shoot("act3-operator-line", ("big",))
    attacker("baseline", "Baseline")
    mode(0, "0 · Off")
    return {
        "provenance": {
            "experiment": "phase9-act3-rehearsal",
            "label": "LIVE",
            "created_at": utc_now(),
            "git_sha": git_sha(),
            "mode_tags": tags,
            "n_visits": len(visits),
        },
        "what": "The full show from the dashboard in one sitting (task 9.8), nothing restarted: "
        "Act 1 Mode 0 + baseline; Act 2 Mode 1 (2a baseline, 2b defense-aware); Act 3 Mode 2 at "
        "the primary point (3a baseline, 3b defense-aware retrained on Mode 2); the same sites "
        "in each, picked in the site picker. Each verdict was read 4 s after the visit "
        "finished. Gauges and the operator's Mode 2 line as the dashboard showed them. Small "
        "n: rehearsal evidence, not an accuracy metric (Exp 3 is: results/exp3/metrics.json)",
        "visits": visits,
    }


def kiosk(s: Shots, url: str, sites: list[str]) -> dict:
    """Every act through the Act row, then the reset (task 11.5)."""
    p = s.big
    st = lambda: state(url)["status"]  # noqa: E731
    acts = state(url)["acts"]
    visits: list[dict] = []
    switches: list[dict] = []

    def applied(a: dict) -> bool:
        c, m = st().get("client") or {}, (st().get("observer") or {}).get("model") or {}
        tag = "m0" if a["attacker"] == "baseline" else c.get("mode_tag")
        return (
            c.get("mode") == a["mode"]
            and bool(c.get("synced"))
            and m.get("attacker") == a["attacker"]
            and m.get("mode_tag") == tag
        )

    for a in acts:
        wait_quiet(p)
        t0 = time.time()
        p.locator(".act", has_text=a["label"]).first.click()
        wait_for(p, lambda _q, x=a: applied(x), 30, f"{a['id']} to take effect")
        took = time.time() - t0
        wait_for(
            p,
            lambda q, x=a: q.locator(".act.on", has_text=x["label"]).count() > 0,
            10,
            f"{a['id']} highlighted",
        )
        print(f"{a['label']} ({a['title']}): applied after {took:.2f} s")
        switches.append({"act": a["id"], "click_to_applied_s": _r(took)})
        for i, site in enumerate(sites, 1):
            rec = timed_visit(s, url, site, f"kiosk-{a['id']}-{i}-{site}", settle_s=3.0)
            rec |= {"act": a["id"], "gauges": gauges(url)}
            visits.append(rec)
    p.get_by_role("button", name="Reset demo").click()
    wait_for(
        p,
        lambda q: applied(acts[0]) and "No visit yet" in q.locator(".visit-line").inner_text(),
        30,
        "the reset",
    )
    time.sleep(1.0)
    s.shoot("kiosk-after-reset", ("big",))
    after = {
        "mode": (st().get("client") or {}).get("mode"),
        "model": (st().get("observer") or {}).get("model"),
        "visit": st().get("visit"),
        "recent_loads_shown": p.locator(".recent li").count(),
        "act_highlighted": p.locator(".act.on").inner_text().splitlines()[0]
        if p.locator(".act.on").count()
        else None,
    }
    return {
        "provenance": {
            "experiment": "phase11-kiosk-rehearsal",
            "label": "LIVE",
            "created_at": utc_now(),
            "git_sha": git_sha(),
            "n_visits": len(visits),
        },
        "what": "The show the way DEMO_RUNBOOK §3 runs it (task 11.5): each act through the "
        "dashboard's Act row (configs/demo.yaml order), the same sites picked in the site picker "
        "for every act, then Reset demo. Seconds from the act click to the state "
        "taking effect (mode at both ends + model), and from each pick to the early and final "
        "guesses (DOM polled every 0.15 s). Small n: rehearsal evidence, not an accuracy metric",
        "acts": switches,
        "visits": visits,
        "after_reset": after,
    }


def replay_acts(s: Shots, url: str, only: list[str]) -> None:
    """Each act's playlist against its attacker; the first replayed verdict of each is kept."""
    p = s.big
    for a in state(url)["acts"]:
        if only and a["id"] not in only:
            continue
        want = ("m0" if a["attacker"] == "baseline" else a["mode_tag"], a["attacker"])
        p.locator(".act", has_text=a["label"]).first.click()

        def applied(_q: Page, want: tuple[str, str] = want) -> bool:
            m = (state(url)["status"].get("observer") or {}).get("model") or {}
            return (m.get("mode_tag"), m.get("attacker")) == want

        wait_for(p, applied, 30, f"{a['id']} to take effect")
        # the act restarts its playlist: wait for that load to begin, so the verdict is the new one
        wait_for(p, load_started, 30, f"the {a['id']} replay")
        wait_for(p, replayed_final, 60, f"a replayed final in {a['id']}")
        time.sleep(0.8)
        s.shoot(a["id"], ("big",))
        print(f"  {a['label']} ({a['title']}): {verdict(p)}")


def act2(s: Shots, url: str, sites: list[str]) -> dict:
    p = s.big
    tag = lambda: (state(url)["status"]["client"] or {}).get("mode_tag")  # noqa: E731
    model = lambda: (state(url)["status"]["observer"] or {}).get("model") or {}  # noqa: E731
    pick(p, "Attacker", "Baseline", lambda _: model().get("attacker") == "baseline", "baseline")
    pick(
        p,
        "Tunnel mode",
        "1 · Padding",
        lambda _: (state(url)["status"]["client"] or {}).get("synced") and tag() != "m0",
        "Mode 1 at both ends",
    )
    mode_tag = tag()
    print(f"Mode 1 on ({mode_tag}), baseline attacker")
    visits = []
    for phase, attacker in (("2a", "baseline"), ("2b", "aware")):
        if attacker == "aware":
            pick(
                p,
                "Attacker",
                "Defense-aware",
                lambda _: (
                    model().get("attacker") == "aware" and model().get("mode_tag") == mode_tag
                ),
                "the defense-aware model",
            )
            print(f"attacker -> defense-aware ({mode_tag})")
        for i, site in enumerate(sites, 1):
            rec = timed_visit(s, url, site, f"act{phase}-{i}-{site}", settle_s=4.0)
            rec |= {"phase": phase, "gauges": gauges(url)}
            visits.append(rec)
    pick(p, "Attacker", "Baseline", lambda _: model().get("attacker") == "baseline", "baseline")
    pick(p, "Tunnel mode", "0 · Off", lambda _: tag() == "m0", "Mode 0")
    return {
        "provenance": {
            "experiment": "phase7-act2-rehearsal",
            "label": "LIVE",
            "created_at": utc_now(),
            "git_sha": git_sha(),
            "mode_tag": mode_tag,
            "n_visits": len(visits),
        },
        "what": "Act 2 rehearsal from the dashboard (task 7.10), nothing restarted: Mode 1 and "
        "the attacker switched with the dashboard's buttons; 2a = baseline (m0-trained) "
        "attacker, 2b = defense-aware attacker retrained on this mode tag; the same sites "
        "picked in each. Each verdict was read 4 s after the visit finished, so after the "
        "browser's close burst. Gauges as the dashboard showed them (BO from the client's "
        "counters, TO vs the m0 median, shaping delay from both ends). Small n: rehearsal "
        "evidence, not an accuracy metric (Exp 2 is: results/exp2/metrics.json)",
        "visits": visits,
    }


def results_view(s: Shots) -> bool:
    """Task 10.7: the results view shows every figure listed in results/index.json."""
    index = json.loads((ROOT / "results" / "index.json").read_text())
    want = sorted(f["path"] for g in index["groups"] for f in g["files"] if f["type"] == "figure")
    p = s.big
    p.get_by_role("button", name="Results").click()
    wait_for(p, lambda q: q.locator(".fig-group").count() > 0, 15, "the figure gallery")
    p.evaluate("document.querySelectorAll('img').forEach(i => { i.loading = 'eager'; })")
    wait_for(
        p,
        lambda q: q.evaluate("[...document.images].every(i => i.complete)"),
        30,
        "every image loaded",
    )
    shown = sorted(p.evaluate("[...document.querySelectorAll('.fig-grid img')].map(i => i.alt)"))
    broken = p.evaluate(
        "[...document.querySelectorAll('.fig-grid img')].filter(i => i.naturalWidth === 0)"
        ".map(i => i.alt)"
    )
    time.sleep(0.5)
    s.shoot("results-cards", ("big",))
    p.locator(".figure-index").scroll_into_view_if_needed()
    p.evaluate("document.querySelector('.figure-index').scrollIntoView({block: 'start'})")
    time.sleep(0.5)
    s.shoot("results-figures", ("big",))
    p.evaluate("document.querySelector('.fig-group:last-of-type').scrollIntoView({block: 'end'})")
    time.sleep(0.5)
    s.shoot("results-figures-end", ("big",))
    ok = shown == want and not broken
    print(
        f"results view: {len(shown)} of {len(want)} indexed figures shown, {len(broken)} broken"
        + ("" if shown == want else f"; missing {sorted(set(want) - set(shown))}")
    )
    return ok


def _r(x: float | None) -> float | None:
    return None if x is None else round(x, 2)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--site", default="python", help="monitored site for the live states")
    ap.add_argument("--background-site", default="w3c", help="unmonitored site (UNKNOWN state)")
    ap.add_argument("--playlist", default="p5-host-replay")
    ap.add_argument("--port", type=int, default=8090)
    ap.add_argument("--act1", help="comma-separated site ids: run the Act 1 rehearsal only")
    ap.add_argument("--act2", help="comma-separated site ids: run the Act 2 rehearsal only")
    ap.add_argument("--act3", help="comma-separated site ids: run Acts 1 -> 2 -> 3 in one sitting")
    ap.add_argument("--kiosk", help="comma-separated site ids: every act via the Act row + reset")
    ap.add_argument(
        "--results",
        action="store_true",
        help="the results view only (no stack needed): every figure of results/index.json shown",
    )
    ap.add_argument(
        "--replay",
        nargs="?",
        const="all",
        help="acts replayed by a host-only observer (no Docker): all, or comma-separated act ids",
    )
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []
    if args.replay:
        with sync_playwright() as pw, host_observer("act1"):
            browser = pw.chromium.launch()
            with console(args.port) as url:
                obs = lambda: state(url)["status"].get("observer")  # noqa: E731
                for _ in range(60):
                    if (obs() or {}).get("model"):
                        break
                    time.sleep(0.5)
                s = Shots(browser, url, prefix="replay-")
                replay_acts(s, url, [] if args.replay == "all" else args.replay.split(","))
                errors += s.errors
                s.close()
            browser.close()
        if errors:
            print("browser console errors/warnings:", *errors, sep="\n  ")
        return 1 if errors else 0
    if args.results:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            with console(args.port) as url:
                s = Shots(browser, url, prefix="")
                shown = results_view(s)
                errors += s.errors
                s.close()
            browser.close()
        if errors:
            print("browser console errors/warnings:", *errors, sep="\n  ")
        return 1 if errors or not shown else 0
    if args.kiosk:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            with console(args.port) as url:
                s = Shots(browser, url, prefix="p11-")
                report = kiosk(s, url, [x.strip() for x in args.kiosk.split(",") if x.strip()])
                errors += s.errors
                s.close()
            browser.close()
        report["browser_console_errors"] = errors
        out = ROOT / "results" / "phase11" / "kiosk_rehearsal.json"
        write_json(out, report)
        print(f"wrote {out.relative_to(ROOT)}")
        return 1 if errors else 0
    if args.act3:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            with console(args.port) as url:
                s = Shots(browser, url, prefix="p9-")
                report = act3(s, url, [x.strip() for x in args.act3.split(",") if x.strip()])
                errors += s.errors
                s.close()
            browser.close()
        report["browser_console_errors"] = errors
        out = ROOT / "results" / "phase9" / "act3_rehearsal.json"
        write_json(out, report)
        print(f"wrote {out.relative_to(ROOT)}")
        return 1 if errors else 0
    if args.act2:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            with console(args.port) as url:
                s = Shots(browser, url, prefix="p7-")
                report = act2(s, url, [x.strip() for x in args.act2.split(",") if x.strip()])
                errors += s.errors
                s.close()
            browser.close()
        report["browser_console_errors"] = errors
        out = ROOT / "results" / "phase7" / "act2_rehearsal.json"
        write_json(out, report)
        print(f"wrote {out.relative_to(ROOT)}")
        return 1 if errors else 0
    if args.act1:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            with console(args.port) as url:
                s = Shots(browser, url)
                report = act1(s, url, [x.strip() for x in args.act1.split(",") if x.strip()])
                errors += s.errors
                s.close()
            browser.close()
        report["browser_console_errors"] = errors
        out = ROOT / "results" / "phase6" / "act1_rehearsal.json"
        write_json(out, report)
        print(f"wrote {out.relative_to(ROOT)}")
        return 1 if errors else 0
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        with console(args.port) as url:
            s = Shots(browser, url)
            print("idle")
            wait_quiet(s.big)
            s.shoot("idle")
            print(f"live load + final ({args.site})")
            print("  verdict:", demo_visit(s, args.site, "live-load", "final"))
            print(f"unknown ({args.background_site}, not in the training set)")
            wait_quiet(s.big)
            verdict = demo_visit(s, args.background_site, None, "unknown")
            print("  verdict:", verdict)
            if not s.big.locator(".name-unknown").count():
                print("  NOTE: the observer did not answer UNKNOWN for this site")
            print(f"replay ({args.playlist})")
            p = s.big
            p.get_by_label("Replay playlist").select_option(args.playlist)
            p.get_by_label("Replay speed").select_option("2")
            p.get_by_role("button", name="Replay", exact=True).click()
            wait_for(p, lambda q: q.locator(".replay-banner").count() > 0, 15, "the REPLAY banner")
            wait_for(p, replayed_final, 90, "a replayed final")
            time.sleep(1.0)
            s.shoot("replay")
            p.get_by_role("button", name="Back to live").click()
            wait_for(p, lambda q: q.locator(".replay-banner").count() == 0, 15, "live again")
            print("results view")
            p.get_by_role("button", name="Results").click()
            wait_for(p, lambda q: q.locator(".card").count() > 0, 15, "result cards")
            time.sleep(1.5)
            s.shoot("results", ("big",))
            errors += s.errors
            s.close()
        print("component disconnected (observer + exit unreachable)")
        cfg = yaml.safe_load((ROOT / "configs" / "console.yaml").read_text())
        cfg["endpoints"].update(
            observer_api=DEAD, observer_ws=DEAD.replace("http", "ws") + "/ws/events", exit_api=DEAD
        )
        with tempfile.TemporaryDirectory() as tmp:
            dead_cfg = Path(tmp) / "console-dead.yaml"
            dead_cfg.write_text(yaml.safe_dump(cfg))
            with console(args.port + 1, dead_cfg) as url:
                s = Shots(browser, url)
                s.shoot("disconnected")
                errors += s.errors
                s.close()
        browser.close()
    if errors:
        print("browser console errors/warnings:", *errors, sep="\n  ")
        return 1
    print("no browser console errors or warnings")
    return 0


if __name__ == "__main__":
    sys.exit(main())
