"""Pure pieces of the console's aggregation (task 6.1): packet batching and display thinning, the
ground-truth binder, the live gauges and the attacker → model mapping. No I/O, no global state.

Ground truth is operator-side knowledge: the console knows which site it asked the browser to
open (a judge visit) or which stored trace the observer is replaying (joined from the index here,
never in the observer). It is shown beside the observer's guess and never sent to the observer.
"""

import json
from collections import OrderedDict, deque
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

Event = Sequence[float | int]  # [t, direction, length], exactly as the observer sends it

REAL_KEYS = ("up_real", "down_real")
WIRE_KEYS = ("up_wire", "down_wire")


def thin(events: Sequence[Event], max_events: int) -> tuple[list[Event], int]:
    """At most `max_events`, evenly spaced and in order, plus how many were left out."""
    n = len(events)
    if n <= max_events:
        return list(events), 0
    return [events[i * n // max_events] for i in range(max_events)], n - max_events


class PacketBatcher:
    """Collects observer packet events between UI flushes (~20 Hz)."""

    def __init__(self, max_events: int) -> None:
        self.max_events = max_events
        self._events: list[Event] = []
        self._source: str | None = None
        self.thinned_total = 0

    def add(self, source: str, events: Iterable[Event]) -> None:
        if source != self._source:
            self._events.clear()  # the caller flushes on every source message; belt and braces
            self._source = source
        self._events.extend(events)

    def flush(self) -> dict[str, Any] | None:
        if not self._events:
            return None
        events, thinned = thin(self._events, self.max_events)
        self._events = []
        self.thinned_total += thinned
        return {"type": "packets", "source": self._source, "events": events, "thinned": thinned}


class PacketHistory:
    """The last `window_s` of packets (by their own clock), so a UI that connects or reloads
    mid-session still sees the waveform. Cleared on a source switch (different time bases)."""

    def __init__(self, window_s: float) -> None:
        self.window_s = window_s
        self.source: str | None = None
        self._events: deque[Event] = deque()

    def add(self, source: str, events: Iterable[Event]) -> None:
        if source != self.source:
            self.clear(source)
        self._events.extend(events)
        if self._events:
            horizon = float(self._events[-1][0]) - self.window_s
            while self._events and float(self._events[0][0]) < horizon:
                self._events.popleft()

    def clear(self, source: str | None = None) -> None:
        self._events.clear()
        self.source = source

    def events(self, max_events: int) -> tuple[list[Event], int]:
        return thin(list(self._events), max_events)


# --- ground truth (operator side) ----------------------------------------------------------------


AFTER_KIND = "after"  # the demo browser's traffic after its page load: late requests, closing


@dataclass
class _AfterMarker:
    truth: "Truth"
    until: float | None  # None: while the visit is active; set when the browser closes


@dataclass(frozen=True)
class Truth:
    label: str  # the site id the operator knows was loaded
    kind: str  # monitored | unmonitored | after (that visit's browser, after its page load) | …
    via: str  # "visit" (the console opened it) | "replay" (joined from the index by trace id)
    ref: str  # the visit id or the replayed trace id

    def as_dict(self) -> dict[str, str]:
        return asdict(self)


class TruthBinder:
    """Binds an expected truth to the next segment the observer starts.

    A visit (or replayed trace) is announced first; the next `segment_start` is its page load.
    If that segment is discarded (too short), the truth waits for the next one, but only while
    its visit or replay item is still active, so it can never land on an unrelated segment.

    The demo browser opens exactly one page. Anything it sends after that page load's segment
    (a site's late requests, then the teardown when the console closes it: TLS close_notify,
    FINs, plus the cover traffic that data starts in a defended mode) can form further segments
    long enough to be kept. While the visit is active, and until `close_window` after the browser
    closed (`expect_close`), such segments get kind `after`, so the dashboard never presents them
    as a page load. Only visits do this; a replayed trace is a single recorded segment.
    """

    def __init__(self, keep: int) -> None:
        self.keep = keep
        self.pending: Truth | None = None
        self._after: _AfterMarker | None = None
        self._active: set[str] = set()
        self._bound: OrderedDict[int, Truth] = OrderedDict()

    def expect(self, truth: Truth) -> None:
        """The page load starts now (a visit's navigation, a replayed trace): the next segment."""
        self._active.add(truth.ref)
        self.pending = truth
        self._after = None

    def expect_launch(self, truth: Truth) -> None:
        """A visit's browser is starting; its page load begins at the navigation (`expect`).
        Segments before that are not this page: e.g. the previous browser's stream closes, which
        can reach the tunnel only as the next browser starts (P11 dry run). They get `after`."""
        self._active.add(truth.ref)
        self.pending = None
        self._arm_after(truth)

    def _arm_after(self, truth: Truth) -> None:
        self._after = _AfterMarker(Truth(truth.label, AFTER_KIND, truth.via, truth.ref), None)

    def expect_close(self, truth: Truth, until: float) -> None:
        """The visit's browser is closing now: its page load has been cut (or failed). `truth`
        names the visit; segments starting up to `until` are its after-load traffic."""
        if self.pending is not None and self.pending.ref == truth.ref:
            self.pending = None  # nothing after this point is the visit's page load
        if self._after is None or self._after.truth.ref != truth.ref:
            self._arm_after(truth)
        assert self._after is not None
        self._after.until = until

    def finish(self, ref: str) -> None:
        """The visit closed (or the next replay item began): no more page loads belong to it."""
        self._active.discard(ref)
        if self.pending is not None and self.pending.ref == ref:
            self.pending = None
        if self._after is not None and self._after.truth.ref == ref and self._after.until is None:
            self._after = None  # it never reached `closing` (failed): nothing to expect

    def on_segment_start(self, seg_id: int, now: float | None = None) -> Truth | None:
        truth, self.pending = self.pending, None
        if truth is not None:
            if truth.via == "visit":
                self._arm_after(truth)  # later segments of this browser are not page loads
        elif self._after is not None:
            m = self._after
            live = m.truth.ref in self._active if m.until is None else now is None or now <= m.until
            if live:
                truth = m.truth
            else:
                self._after = None
        if truth is not None:
            self._bound[seg_id] = truth
            while len(self._bound) > self.keep:
                self._bound.popitem(last=False)
        return truth

    def on_segment_end(self, seg_id: int, kept: bool) -> None:
        if kept:
            return
        truth = self._bound.pop(seg_id, None)
        if (
            truth is not None
            and truth.kind != AFTER_KIND
            and truth.ref in self._active
            and self.pending is None
        ):
            self.pending = truth

    def get(self, seg_id: int) -> Truth | None:
        return self._bound.get(seg_id)

    def clear(self) -> None:
        self.pending = None
        self._after = None
        self._active.clear()
        self._bound.clear()


# --- live gauges (EXPERIMENTS §3.4) --------------------------------------------------------------


def bo_live(before: Mapping[str, int], after: Mapping[str, int]) -> float | None:
    """(wire − raw) / raw over both directions between two tunnel-counter readings; None
    without real traffic in between. 0 in Mode 0 by construction (wire == real)."""
    raw = sum(after[k] - before[k] for k in REAL_KEYS)
    wire = sum(after[k] - before[k] for k in WIRE_KEYS)
    if raw <= 0:
        return None
    return (wire - raw) / raw


SHAPING_DELAY = "shaping_delay_ms"
SHAPING_HELD = "shaping_held"


def with_shaping_delay(
    client_counters: Mapping[str, Any], exit_counters: Mapping[str, Any] | None
) -> dict[str, Any]:
    """The client's counters plus the delay both shapers have added so far and the frames they
    held (each end holds back only what it sends: client up + exit down). Left out when the exit
    can't be read."""
    out = dict(client_counters)
    if exit_counters is not None and "up_delay_ms" in out and "down_delay_ms" in exit_counters:
        out[SHAPING_DELAY] = float(out["up_delay_ms"]) + float(exit_counters["down_delay_ms"])
        out[SHAPING_HELD] = int(out.get("up_held", 0)) + int(exit_counters.get("down_held", 0))
    return out


def delay_live(before: Mapping[str, Any] | None, after: Mapping[str, Any] | None) -> float | None:
    """Shaping delay added between two readings of `with_shaping_delay` (None if unknown)."""
    if not before or not after or SHAPING_DELAY not in before or SHAPING_DELAY not in after:
        return None
    return round(float(after[SHAPING_DELAY]) - float(before[SHAPING_DELAY]), 3)


def delay_mean_live(
    before: Mapping[str, Any] | None, after: Mapping[str, Any] | None
) -> float | None:
    """Mean hold per held frame between two readings (Mode 2); None if no frame was held."""
    total = delay_live(before, after)
    if total is None or not before or not after or SHAPING_HELD not in after:
        return None
    held = int(after[SHAPING_HELD]) - int(before.get(SHAPING_HELD, 0))
    return round(total / held, 3) if held > 0 else None


def to_live(page_load_ms: float | None, baseline_ms: float | None) -> float | None:
    """(this visit's page load − the site's median m0 page load) / that median."""
    if page_load_ms is None or baseline_ms is None or baseline_ms <= 0:
        return None
    return (page_load_ms - baseline_ms) / baseline_ms


@dataclass(frozen=True)
class PageLoadBaseline:
    path: str  # repo-relative, shown next to the gauge
    medians_ms: Mapping[str, float]
    provenance: Mapping[str, Any]

    def median(self, site_id: str | None) -> float | None:
        return None if site_id is None else self.medians_ms.get(site_id)


def load_page_load_baseline(path: Path, rel: str) -> PageLoadBaseline | None:
    """`results/baselines/page_load_m0.json` (cipherpeek eval baselines), or None if absent."""
    if not path.exists():
        return None
    doc = json.loads(path.read_text(encoding="utf-8"))
    medians = {s: float(v["median_ms"]) for s, v in doc["sites"].items()}
    return PageLoadBaseline(rel, medians, doc.get("provenance", {}))


# --- attacker → model ----------------------------------------------------------------------------

ATTACKERS = ("baseline", "aware")


def attacker_mode_tag(attacker: str, mode_tag: str) -> str:
    """The dataset a model was trained on: the baseline attacker always uses Mode 0 traffic; the
    defense-aware attacker retrained on traffic of exactly the tunnel's current mode and parameter
    set (`mode_tag`, e.g. m1-<config_id>; EXPERIMENTS §5, THREAT_MODEL §7)."""
    if attacker == "baseline":
        return "m0"
    if attacker == "aware":
        return mode_tag
    raise ValueError(f"attacker must be one of {ATTACKERS}, got {attacker!r}")
