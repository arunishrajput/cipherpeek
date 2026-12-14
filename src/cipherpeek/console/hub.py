"""The console's aggregator (task 6.1, ARCHITECTURE §14): one state, fanned out to every UI client
over one WebSocket.

Inputs: the observer's WebSocket (forwarded message for message, packets re-batched at ~20 Hz),
the polled client `/status`, exit `/stats`, observer `/status` + `/models` (~2 Hz), and judge
visits from the browser worker. Every component can be down; its part of the state is then
`null` with an error and the UI shows "disconnected" for that panel.

Everything here runs on the console's event loop. The browser worker thread reaches it only
through `loop.call_soon_threadsafe(hub.on_visit_event, …)`.
"""

import asyncio
import contextlib
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from cipherpeek.console.config import ConsoleConfig
from cipherpeek.console.stream import (
    AFTER_KIND,
    PacketBatcher,
    PacketHistory,
    PageLoadBaseline,
    Truth,
    TruthBinder,
    bo_live,
    delay_live,
    delay_mean_live,
    to_live,
    with_shaping_delay,
)

COMPONENTS = ("client", "exit", "observer", "models")
SEGMENT_MESSAGES = ("segment_start", "segment_end", "prediction", "truth", "replay_item")
SNAPSHOT_MAX_EVENTS_FACTOR = 10  # a snapshot carries at most this many UI batches of history

TruthLookup = Callable[[str], Truth | None]


@dataclass
class Component:
    data: dict[str, Any] | None = None
    error: str | None = "not polled yet"
    since: float = field(default_factory=time.time)

    def update(self, data: dict[str, Any] | None, error: str | None, now: float) -> None:
        if (data is None) != (self.data is None):
            self.since = now
        self.data, self.error = data, error


class UiClient:
    def __init__(self, queue_max: int) -> None:
        self.queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=queue_max)
        self.dropped = 0

    def offer(self, msg: dict[str, Any]) -> None:
        try:
            self.queue.put_nowait(msg)
        except asyncio.QueueFull:
            self.dropped += 1  # a slow UI loses messages, never the console


class Hub:
    def __init__(
        self,
        cfg: ConsoleConfig,
        truth_lookup: TruthLookup,
        baseline: PageLoadBaseline | None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.cfg = cfg
        self.clock = clock
        self.truth_lookup = truth_lookup
        self.baseline = baseline
        st = cfg.stream
        self.batcher = PacketBatcher(st.ui_batch_max_events)
        self.history = PacketHistory(st.history_s)
        self.truths = TruthBinder(max(st.history_segments, 1) * 4)
        self.recent: deque[dict[str, Any]] = deque(maxlen=st.history_segments * 4)
        self.clients: set[UiClient] = set()
        self.components = {name: Component() for name in COMPONENTS}
        self.observer_ws = Component(error="connecting")
        self.hello: dict[str, Any] | None = None
        self.source: str | None = None  # from the observer stream (hello / source messages)
        self.replay_ref: str | None = None
        self.visit: dict[str, Any] | None = None  # the current or last judge visit
        self.ui_dropped_total = 0

    # --- UI clients -------------------------------------------------------------------------

    def add_client(self) -> UiClient:
        c = UiClient(self.cfg.stream.ui_client_queue_max)
        self.clients.add(c)
        return c

    def remove_client(self, c: UiClient) -> None:
        self.clients.discard(c)
        self.ui_dropped_total += c.dropped

    def broadcast(self, msg: dict[str, Any]) -> None:
        for c in self.clients:
            c.offer(msg)

    # --- the observer stream ----------------------------------------------------------------

    def on_observer_state(self, connected: bool, error: str | None = None) -> None:
        self.flush_packets()
        self.observer_ws.update({"connected": True} if connected else None, error, self.clock())
        if not connected:
            self.hello = None
        self.broadcast({"type": "observer_link", "connected": connected, "error": error})

    def on_observer_message(self, msg: dict[str, Any]) -> None:
        kind, src = msg.get("type"), msg.get("source")
        if kind == "packets":
            events = msg.get("events") or []
            self.batcher.add(src, events)
            self.history.add(src, events)
            return
        self.flush_packets()  # keeps the exact order: packets before the event that follows
        follow: list[dict[str, Any]] = []
        if kind == "hello" or kind == "source":
            new_source = src if kind == "hello" else msg.get("kind")
            if kind == "hello":
                self.hello = msg
            if new_source != self.source:
                self._reset_stream(new_source)
        elif kind == "replay_item":
            if self.replay_ref is not None:
                self.truths.finish(self.replay_ref)
            self.replay_ref = str(msg.get("trace_id"))
            truth = self.truth_lookup(self.replay_ref)
            if truth is not None:
                self.truths.expect(truth)
        elif kind == "segment_start":
            truth = self.truths.on_segment_start(int(msg["seg_id"]), self.clock())
            if truth is not None:
                follow.append(
                    {"type": "truth", "source": src, "seg_id": msg["seg_id"], **truth.as_dict()}
                )
        elif kind == "segment_end":
            self.truths.on_segment_end(int(msg["seg_id"]), bool(msg.get("kept")))
        elif kind == "model" and self.hello is not None:
            model = {k: msg[k] for k in ("mode_tag", "attacker", "algo")}
            self.hello = {**self.hello, "model": model}
        for m in (msg, *follow):
            if m.get("type") in SEGMENT_MESSAGES:
                self.recent.append(m)
            self.broadcast(m)

    def reset_view(self) -> None:
        """The kiosk's reset (task 11.5): forget the shown history and the last visit, so the
        next judge starts from an empty dashboard. The API refuses it while a visit runs."""
        self.flush_packets()
        self._reset_stream(self.source)
        self.visit = None
        self.broadcast({"type": "reset"})

    def _reset_stream(self, source: str | None) -> None:
        self.source = source
        self.history.clear(source)
        self.truths.clear()
        self.recent.clear()
        self.replay_ref = None

    def flush_packets(self) -> None:
        msg = self.batcher.flush()
        if msg is not None:
            self.broadcast(msg)

    # --- polled components ------------------------------------------------------------------

    def set_component(self, name: str, data: dict[str, Any] | None, error: str | None) -> None:
        self.components[name].update(data, error, self.clock())

    # --- judge visits (posted from the browser worker thread via call_soon_threadsafe) ------

    def visit_busy(self) -> bool:
        return self.visit is not None and self.visit.get("stage") not in ("done", "error")

    def on_visit_event(self, ev: dict[str, Any]) -> None:
        stage = ev["stage"]
        prev = self.visit if self.visit and self.visit.get("visit_id") == ev["visit_id"] else {}
        visit = {**prev, **ev}
        if stage == "launching":
            self.truths.expect_launch(Truth(ev["site_id"], ev["kind"], "visit", ev["visit_id"]))
            client = self.components["client"].data
            visit["mode"] = client["mode"] if client else None  # the tunnel mode of this load
        if stage == "navigating":  # the page load starts: the next segment is this site's
            self.truths.expect(Truth(ev["site_id"], ev["kind"], "visit", ev["visit_id"]))
        if stage == "closing":  # the page load was cut; what follows is the browser closing
            self.truths.expect_close(
                Truth(ev["site_id"], AFTER_KIND, "visit", ev["visit_id"]),
                self.clock() + self.cfg.stream.close_burst_window_s,
            )
        if stage in ("done", "error"):
            self.truths.finish(ev["visit_id"])
            visit["finished_at"] = self.clock()
        self.visit = visit
        self.broadcast({"type": "visit", "visit": self.public_visit()})

    def public_visit(self) -> dict[str, Any] | None:
        """The visit as the UI sees it (operator side): no counters, no URLs."""
        if self.visit is None:
            return None
        hidden = ("counters_before", "counters_after")
        return {k: v for k, v in self.visit.items() if k not in hidden}

    # --- gauges -----------------------------------------------------------------------------

    def gauges(self) -> dict[str, Any]:
        v = self.visit or {}
        site = v.get("site_id")
        before, after = v.get("counters_before"), v.get("counters_after")
        if before is not None and after is None and self.visit_busy():
            client, exit_ = self.components["client"].data, self.components["exit"].data
            after = (
                with_shaping_delay(client["counters"], exit_["counters"] if exit_ else None)
                if client
                else None
            )
        bo = bo_live(before, after) if before is not None and after is not None else None
        base = self.baseline.median(site) if self.baseline else None
        to = to_live(v.get("page_load_ms"), base) if v.get("stage") == "done" else None
        return {
            "bo": {
                "value": bo,
                "site_id": site,
                "live": self.visit_busy(),
                "source": "client tunnel counters, this page load",
            },
            "to": {
                "value": to,
                "site_id": site,
                "mode": v.get("mode"),
                "page_load_ms": v.get("page_load_ms"),
                "baseline_ms": base,
                "source": self.baseline.path if self.baseline else None,
                "shaping_delay_ms": delay_live(before, after),  # client up + exit down
                "shaping_delay_mean_ms": delay_mean_live(before, after),  # per held frame
            },
        }

    # --- outgoing state ---------------------------------------------------------------------

    def health(self) -> dict[str, dict[str, Any]]:
        c, e, o, m = (self.components[k] for k in COMPONENTS)
        obs = o.data or {}
        tunnel = (c.data or {}).get("tunnel", {}).get("state")
        models = m.data or {}
        active = next((x for x in models.get("models", []) if x.get("active")), None)
        replay = obs.get("source") == "replay"
        return {
            "client": {
                "ok": c.data is not None and tunnel == "connected",
                "detail": tunnel or c.error,
            },
            "exit": {"ok": e.data is not None, "detail": "up" if e.data else e.error},
            "observer": {
                "ok": o.data is not None and self.observer_ws.data is not None,
                "detail": (
                    "stream connected"
                    if self.observer_ws.data
                    else f"stream: {self.observer_ws.error}"
                )
                if o.data
                else o.error,
            },
            "capture": {
                "ok": bool(obs.get("capturing")) or replay,
                "detail": "replay (capture ignored)"
                if replay
                else ("capturing" if obs.get("capturing") else "not capturing"),
            },
            "models": {
                "ok": active is not None and bool(active.get("loaded")),
                "detail": f"{sum(1 for x in models.get('models', []) if x.get('loaded'))}"
                " pairs loaded"
                if m.data
                else m.error,
            },
            "browser": {
                "ok": (self.visit or {}).get("stage") != "error",
                "detail": (self.visit or {}).get("stage", "idle"),
            },
        }

    def status_message(self) -> dict[str, Any]:
        now = self.clock()
        c, e, o, m = (self.components[k] for k in COMPONENTS)
        return {
            "type": "status",
            "t": now,
            "health": self.health(),
            "client": _slim_client(c.data),
            "exit": _slim_exit(e.data),
            "observer": _slim_observer(o.data),
            "models": m.data,
            "gauges": self.gauges(),
            "visit": self.public_visit(),
            "ui": {
                "clients": len(self.clients),
                "thinned": self.batcher.thinned_total,
                "dropped": self.ui_dropped_total + sum(x.dropped for x in self.clients),
            },
        }

    def snapshot(self) -> dict[str, Any]:
        events, thinned = self.history.events(
            self.cfg.stream.ui_batch_max_events * SNAPSHOT_MAX_EVENTS_FACTOR
        )
        return {
            "type": "snapshot",
            "source": self.source,
            "hello": self.hello,
            "observer_link": {
                "connected": self.observer_ws.data is not None,
                "error": self.observer_ws.error,
            },
            "packets": {"source": self.history.source, "events": events, "thinned": thinned},
            "recent": list(self.recent),
            "status": self.status_message(),
        }


def _slim_client(d: dict[str, Any] | None) -> dict[str, Any] | None:
    if d is None:
        return None
    return {
        "mode": d["mode"],
        "mode_tag": d.get("mode_tag", f"m{d['mode']}"),
        "mode_exit": d.get("mode_exit"),
        "synced": d.get("synced", True),
        "supported_modes": d.get("supported_modes", [d["mode"]]),
        "tunnel": d["tunnel"]["state"],
        "connects": d["tunnel"]["connects"],
        "streams_active": d["streams"]["active"],
        "counters": d["counters"],
        # Operator-side only (the operator panel; never sent to the observer): the Mode 2 point
        # and the current page load's template, routing and cells.
        "variants": d.get("variants", []),
        "mode2": d.get("mode2"),
    }


def _slim_exit(d: dict[str, Any] | None) -> dict[str, Any] | None:
    if d is None:
        return None
    return {
        "sessions_active": d["sessions"]["active"],
        "streams_active": d["streams"]["active"],
        "counters": d["counters"],
        "mode2": (d.get("mode2") or [None])[0],  # operator-side, as for the client
    }


def _slim_observer(d: dict[str, Any] | None) -> dict[str, Any] | None:
    if d is None:
        return None
    replay = d.get("replay")
    seg = d.get("segmenter") or {}
    cap = d.get("capture") or {}
    clock, rate = d["now"], 1.0
    if d.get("source") == "replay" and replay:
        clock = replay["clock"]
        rate = 0.0 if replay.get("finished") else float(replay["speed"])
    with contextlib.suppress(KeyError, TypeError):
        replay = {k: replay[k] for k in ("n_items", "speed", "loop", "running", "finished")} | {
            "item": (replay.get("current") or {}).get("item")
        }
    return {
        "source": d.get("source"),
        "capturing": d.get("capturing"),
        "clock": clock,
        "clock_rate": rate,
        "idle_s": d.get("idle_s"),
        "queue_drops": cap.get("queue_drops"),
        "ws_dropped": (d.get("ws") or {}).get("dropped"),
        "segmenter": {
            k: seg.get(k)
            for k in (
                "version",
                "state",
                "current_packets",
                "kept",
                "discarded",
                "idle_gap_s",
                "min_packets",
            )
        },
        "replay": replay,
        "model": d.get("model"),
        "predictions": d.get("predictions"),
    }
