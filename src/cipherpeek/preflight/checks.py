"""Pure check logic for the preflight: each function turns what a component reported into a
verdict. All I/O lives in `preflight.cli`, so these are unit-tested with canned answers."""

import json
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

from cipherpeek.models.registry import LiveEntry

Status = Literal["PASS", "WARN", "FAIL", "SKIP"]
GB = 1024**3
DEMO_MODES = (0, 1, 2)

# Run inside a tunnel end (client or exit): find the tunnel interface by its route, as
# scripts/net/disable_offloads.sh does, then print its MTU and offload features.
IFACE_SCRIPT = (
    'i=$(ip -4 route show to exact "$TUNNEL_SUBNET" | '
    "awk '{for (k = 1; k < NF; k++) if ($k == \"dev\") { print $(k + 1); exit }}'); "
    'echo "iface=$i"; echo "mtu=$(cat /sys/class/net/$i/mtu)"; ethtool -k "$i"'
)


@dataclass
class Check:
    name: str
    status: Status
    detail: str
    seconds: float = 0.0
    data: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def passed(name: str, detail: str, **data: Any) -> Check:
    return Check(name, "PASS", detail, data=data)


def failed(name: str, detail: str, **data: Any) -> Check:
    return Check(name, "FAIL", detail, data=data)


# --- Docker -----------------------------------------------------------------------------------


def parse_compose_ps(text: str) -> list[dict[str, Any]]:
    """`docker compose ps --format json`: a JSON array (older) or one object per line (newer)."""
    text = text.strip()
    if not text:
        return []
    if text.startswith("["):
        return list(json.loads(text))
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def eval_compose(rows: list[dict[str, Any]], services: Sequence[str]) -> Check:
    by_service = {r.get("Service"): r for r in rows}
    bad: list[str] = []
    for svc in services:
        row = by_service.get(svc)
        if row is None:
            bad.append(f"{svc}: not running")
        elif row.get("State") != "running" or row.get("Health") != "healthy":
            bad.append(f"{svc}: {row.get('State')}/{row.get('Health') or 'no health'}")
    if bad:
        return failed("compose", "; ".join(bad) + " → run `make up`")
    return passed("compose", f"{', '.join(services)} running and healthy")


# --- the tunnel ---------------------------------------------------------------------------------


def aware_tags(entries: Iterable[LiveEntry]) -> list[str]:
    return sorted({e.mode_tag for e in entries if e.attacker == "aware"})


def eval_tunnel(status: dict[str, Any], tags: Sequence[str]) -> Check:
    """Connected, both ends in the same mode, Modes 0-2 offered, and every defense-aware model's
    mode tag is a default variant (the configuration the dashboard's mode buttons switch to)."""
    tunnel = (status.get("tunnel") or {}).get("state")
    problems: list[str] = []
    if tunnel != "connected":
        problems.append(f"tunnel {tunnel or 'unknown'}")
    if not status.get("synced"):
        problems.append(
            f"ends not in sync (client {status.get('mode_client')}, exit {status.get('mode_exit')})"
        )
    missing_modes = sorted(set(DEMO_MODES) - set(status.get("supported_modes") or []))
    if missing_modes:
        problems.append(
            f"modes {missing_modes} not offered (Mode 2 books: `cipherpeek mode2 build`)"
        )
    defaults = {v.get("mode_tag") for v in status.get("variants") or [] if v.get("default")}
    no_variant = [t for t in tags if t not in defaults]
    if no_variant:
        problems.append(f"no default tunnel variant for the aware models {no_variant}")
    if problems:
        return failed("tunnel", "; ".join(problems))
    return passed(
        "tunnel",
        f"connected · mode {status.get('mode')} at both ends · modes 0/1/2 offered · "
        f"aware models match {', '.join(tags) or 'none'}",
        mode_tag=status.get("mode_tag"),
    )


# --- the capture interface ---------------------------------------------------------------------


def parse_iface_report(text: str) -> dict[str, Any]:
    """The output of IFACE_SCRIPT -> {iface, mtu, features: {name: "on"/"off"}}."""
    out: dict[str, Any] = {"iface": None, "mtu": None, "features": {}}
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("iface="):
            out["iface"] = line.split("=", 1)[1] or None
        elif line.startswith("mtu="):
            value = line.split("=", 1)[1]
            out["mtu"] = int(value) if value.isdigit() else None
        elif ": " in line and not raw.startswith(("\t", " ")):
            name, state = line.split(": ", 1)
            out["features"][name] = state.split()[0] if state else ""
    return out


def eval_iface(end: str, report: dict[str, Any], mtu: int, offloads: Sequence[str]) -> list[str]:
    """Problems with one tunnel end's interface (empty: fine)."""
    if not report.get("iface"):
        return [f"{end}: no interface routes the tunnel subnet"]
    problems = []
    if report.get("mtu") != mtu:
        problems.append(f"{end} {report['iface']}: MTU {report.get('mtu')} (expected {mtu})")
    on = [f for f in offloads if report["features"].get(f) != "off"]
    if on:
        problems.append(f"{end} {report['iface']}: still on: {', '.join(on)}")
    return problems


def eval_observer_capture(status: dict[str, Any], client_iface: str | None) -> list[str]:
    problems = []
    if not status.get("capturing"):
        problems.append("observer not capturing")
    if status.get("source") != "live":
        problems.append(f"observer source is {status.get('source')} (switch back to live)")
    if client_iface and status.get("iface") != client_iface:
        problems.append(f"observer captures {status.get('iface')}, the tunnel is {client_iface}")
    drops = (status.get("capture") or {}).get("queue_drops")
    if drops:
        problems.append(f"{drops} capture queue drops since the observer started")
    return problems


# --- models -------------------------------------------------------------------------------------


def eval_models(observer_models: dict[str, Any], entries: Sequence[LiveEntry]) -> Check:
    """Every configs/live.yaml pair is loaded in the observer, with the same model ids (a
    mismatch means the image's baked configs/ is older than the host's: `make up` rebuilds)."""
    rows = {(r["mode_tag"], r["attacker"], r["algo"]): r for r in observer_models.get("models", [])}
    problems = []
    for e in entries:
        row = rows.pop((e.mode_tag, e.attacker, e.algo), None)
        name = f"{e.mode_tag}/{e.attacker}/{e.algo}"
        if row is None:
            problems.append(f"{name} missing in the observer")
        elif not row.get("loaded") or row.get("error"):
            problems.append(f"{name} not loaded: {row.get('error')}")
        elif (
            (row.get("final") or {}).get("model_id"),
            (row.get("early") or {}).get("model_id"),
        ) != (
            e.final,
            e.early,
        ):
            problems.append(f"{name}: the observer runs other model ids")
    problems += [f"{'/'.join(k)} loaded but not in configs/live.yaml" for k in rows]
    if not entries:
        problems.append("configs/live.yaml lists no models (`cipherpeek train`)")
    if problems:
        hint = (
            " → `make up` rebuilds the image after a retrain"
            if rows or any("other model ids" in p for p in problems)
            else ""
        )
        return failed("models", "; ".join(problems) + hint)
    active = observer_models.get("active") or {}
    return passed(
        "models",
        f"{len(entries)} live pairs loaded ({len(entries) * 2} models) · active "
        f"{active.get('mode_tag')}/{active.get('attacker')}/{active.get('algo')}",
    )


# --- host -------------------------------------------------------------------------------------


def eval_disk(free_bytes: int, min_free_gb: float) -> Check:
    free_gb = free_bytes / GB
    detail = f"{free_gb:.1f} GB free (minimum {min_free_gb:g} GB)"
    return passed("disk", detail) if free_gb >= min_free_gb else failed("disk", detail)


def eval_power(pmset_text: str | None) -> Check:
    if pmset_text is None:
        return Check("power", "SKIP", "not macOS (pmset unavailable)")
    if "AC Power" in pmset_text:
        return passed("power", "on AC power")
    return Check("power", "WARN", "on battery: plug in the charger before the demo")


def eval_console_snapshot(snapshot: dict[str, Any], need: Sequence[str]) -> list[str]:
    problems = []
    link = snapshot.get("observer_link") or {}
    if not link.get("connected"):
        problems.append(f"console not connected to the observer stream ({link.get('error')})")
    health = (snapshot.get("status") or {}).get("health") or {}
    for comp in need:
        h = health.get(comp) or {}
        if not h.get("ok"):
            problems.append(f"health bar: {comp} {h.get('detail') or 'unknown'}")
    return problems


# --- watching one judge visit / one replayed trace on the console's UI WebSocket ---------------


@dataclass
class VisitWatch:
    """Collects one visit's outcome from console messages: its truth-bound segments (operator
    side: the console binds a visit to the segments it opened) and their final predictions."""

    visit_id: str
    stage: str = "queued"
    error: str | None = None
    finished: bool = False
    segs: list[int] = field(default_factory=list)
    finals: dict[int, dict[str, Any]] = field(default_factory=dict)

    def feed(self, msg: dict[str, Any]) -> None:
        kind = msg.get("type")
        if kind == "visit":
            v = msg.get("visit") or {}
            if v.get("visit_id") == self.visit_id:
                self.stage = v.get("stage", self.stage)
                if self.stage in ("done", "error"):
                    self.finished = True
                    self.error = v.get("error") or v.get("nav_error")
        elif kind == "truth" and msg.get("ref") == self.visit_id and msg.get("kind") != "after":
            self.segs.append(int(msg["seg_id"]))
        elif kind == "prediction" and msg.get("stage") == "final" and msg.get("source") == "live":
            self.finals[int(msg["seg_id"])] = msg

    def final(self) -> dict[str, Any] | None:
        """The page's verdict: the final prediction of its first kept segment."""
        return next((self.finals[s] for s in self.segs if s in self.finals), None)


@dataclass
class ReplayWatch:
    """The first replayed page's final verdict after a source switch. The observer publishes a
    `source` message before the new replay's first packet, so anything earlier (an old replay
    still finishing) is ignored."""

    armed: bool = False
    started: set[int] = field(default_factory=set)
    truths: dict[int, str] = field(default_factory=dict)
    pred: dict[str, Any] | None = None

    def feed(self, msg: dict[str, Any]) -> None:
        kind = msg.get("type")
        if kind == "source":
            self.armed = msg.get("kind") == "replay"
            self.started.clear()
            return
        if not self.armed or msg.get("source") != "replay":
            return
        seg = msg.get("seg_id")
        if kind == "segment_start":
            self.started.add(int(seg))
        elif kind == "truth":
            self.truths[int(seg)] = str(msg.get("label"))
        elif kind == "prediction" and msg.get("stage") == "final" and int(seg) in self.started:
            self.pred = self.pred or msg

    def truth(self) -> str | None:
        return None if self.pred is None else self.truths.get(int(self.pred["seg_id"]))


def describe_prediction(pred: dict[str, Any], truth: str | None) -> str:
    """'python 93 % ✓' / 'UNKNOWN (truth python)': operator-side wording, live check only."""
    top = (pred.get("top3") or [{}])[0]
    if pred.get("unknown"):
        guess = "UNKNOWN"
    else:
        guess = f"{top.get('label')} {100 * float(top.get('p', 0)):.0f} %"
    if truth is None:
        return guess
    if pred.get("unknown"):
        return f"{guess} (truth {truth})"
    return f"{guess} {'✓' if top.get('label') == truth else '✗ (truth ' + truth + ')'}"


def summary(checks: Sequence[Check]) -> tuple[bool, str]:
    fails = [c.name for c in checks if c.status == "FAIL"]
    warns = [c.name for c in checks if c.status == "WARN"]
    if fails:
        return False, f"FAIL: {', '.join(fails)}" + (
            f" (warnings: {', '.join(warns)})" if warns else ""
        )
    return True, "PASS" + (f" with warnings: {', '.join(warns)}" if warns else "")
