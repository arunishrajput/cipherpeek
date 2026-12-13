"""The observer service (ARCHITECTURE §10): source -> segmenter -> recorder + inference + WebSocket.

Everything here sees only (t, direction, length). The capture source is the only component that
ever touched addresses, and it hands over nothing but PacketEvent. The replay source hands over
PacketEvents read from stored 3-column traces.

Sources (task 5.3). `live` is the capture; `replay` plays a label-free playlist of stored traces.
Exactly one feeds the pipeline. The capture keeps running while replay is active (its packets are
counted, not segmented), so the observer stays healthy and `/idle` keeps describing the real
tunnel. Switching finishes the open segment and starts a fresh segmenter (ids keep counting), and
every WebSocket message carries the active source.

Live cutoffs: a ticker calls `segmenter.tick(now - tick_lag_s)` every `tick_interval_s`, so a load
closes on silence without waiting for the next packet. The lag keeps the tick behind packets that
are still in the capture pipe, which is what keeps live cuts identical to batch cuts. In replay,
`now` is the replay's virtual clock, which never runs ahead of the next packet.

Inference (task 5.1). When a segment starts, the active model pair is bound to it, so a hot swap
takes effect from the next segment (task 5.2). The early model predicts once the segment holds its
n packets; the final model predicts when the segment closes (kept segments only). `latency_ms`
is measured from that trigger (the n-th packet processed, or the cutoff) to the prediction being
handed to the WebSocket. `cutoff_lag_ms` reports how long after the silence deadline the cut was
made (the tick lag by design); it isn't part of the inference latency.
"""

import asyncio
import contextlib
import logging
import os
import platform
import time
from collections.abc import AsyncIterator, Sequence
from dataclasses import asdict
from typing import Any, Protocol

from cipherpeek.capture import TsharkSource
from cipherpeek.common import paths
from cipherpeek.common.schema import PacketEvent, to_trace
from cipherpeek.observer.broadcast import Broadcaster
from cipherpeek.observer.config import ObserverConfig
from cipherpeek.observer.inference import LoadedModel, ModelBank, ModelKey, ModelPair
from cipherpeek.observer.recorder import Recorder
from cipherpeek.observer.replay import Playlist, ReplayItem, ReplaySource
from cipherpeek.observer.segmenter import (
    END_GAP,
    END_MAX_DURATION,
    END_MAX_PACKETS,
    Notice,
    Segment,
    SegmentEnd,
    Segmenter,
    SegmentStart,
)

log = logging.getLogger(__name__)

SOURCE_LIVE = "live"
SOURCE_REPLAY = "replay"
SOURCES = (SOURCE_LIVE, SOURCE_REPLAY)


# Where the observer runs (in Docker: the Desktop VM), for latency reports. No host names.
RUNTIME = {
    "system": platform.system(),
    "machine": platform.machine(),
    "python": platform.python_version(),
    "cpu_count": os.cpu_count(),
}


class Source(Protocol):
    capturing: bool
    failed: bool
    iface: str | None
    started_at: float | None

    @property
    def stats(self) -> Any: ...  # as_dict(), last_packet_t

    async def start(self) -> None: ...
    async def close(self) -> None: ...
    def __aiter__(self) -> AsyncIterator[PacketEvent]: ...


class SourceConflict(RuntimeError):
    """The requested source switch can't happen now (e.g. a recording is armed)."""


class InferenceOff(RuntimeError):
    """No models are loaded in this observer."""


class ObserverService:
    def __init__(
        self,
        cfg: ObserverConfig,
        source: Source | None = None,
        *,
        capture: bool = True,
        bank: ModelBank | None = None,
    ) -> None:
        """`source` replaces the live capture (tests); `capture=False` runs without any live
        capture (host-only replay); `bank` holds the preloaded models (None: no inference)."""
        self.cfg = cfg
        svc = cfg.service
        self.live: Source | None = (
            source if source is not None else (TsharkSource(cfg.capture) if capture else None)
        )
        self.active = SOURCE_LIVE if self.live is not None else SOURCE_REPLAY
        self.replay: ReplaySource | None = None
        self.data_dir = paths.resolve(svc.data_dir)
        self.segmenter = Segmenter(cfg.segmenter)
        self.recorder = Recorder(self.data_dir, svc.record_timeout_max_s, svc.record_history_max)
        self.broadcaster = Broadcaster(
            self.active, svc.ws_batch_max_events, svc.ws_client_queue_max
        )
        if bank is not None and bank.segmenter_version not in (None, self.segmenter.version):
            raise ValueError(
                f"models were checked against segmenter {bank.segmenter_version}, "
                f"the observer runs {self.segmenter.version}"
            )
        self.bank = bank
        self.fatal: asyncio.Future[object] = asyncio.get_running_loop().create_future()
        self._tasks: list[asyncio.Task[None]] = []
        self._replay_task: asyncio.Task[None] | None = None
        self.events_consumed = 0
        self.live_ignored = 0  # live packets that arrived while replay was the active source
        # Capture-to-pipeline lag (wall clock at consume minus kernel capture time) of the most
        # recent live event, and the largest seen. tick_lag_s must stay above it (ADR-004).
        self.lag_s_last: float | None = None
        self.lag_s_max = 0.0
        self._bound: tuple[int, ModelPair] | None = None  # model pair of the open segment
        self._early_done: int | None = None  # seg id of the last early prediction
        self.predictions = {"early": 0, "final": 0, "errors": 0}

    async def start(self) -> None:
        if self.live is not None:
            await self.live.start()
            self._tasks.append(asyncio.create_task(self._consume_live()))
        self._tasks += [
            asyncio.create_task(self._tick_loop()),
            asyncio.create_task(self._flush_loop()),
        ]
        active = self.bank.active_key if self.bank else None
        log.info(
            "observer running: source %s, segmenter %s, model %s",
            self.active,
            self.segmenter.version,
            "/".join(active.as_dict().values()) if active else "none",
        )

    # --- pipeline ---------------------------------------------------------------------------

    async def _consume_live(self) -> None:
        assert self.live is not None
        try:
            async for event in self.live:
                if self.active == SOURCE_LIVE:
                    self.on_event(event)
                else:
                    self.live_ignored += 1
        except Exception as exc:  # a bug here must not leave a silent, half-dead observer
            log.exception("observer pipeline failed")
            self._fail(exc)
            return
        if self.live.failed:
            self._fail("capture ended")

    async def _consume_replay(self, src: ReplaySource) -> None:
        try:
            async for event in src:
                self.on_event(event)
        except Exception:  # a broken trace file stops this replay, not the observer
            log.exception("replay failed")
            src.failed = True

    def on_event(self, event: PacketEvent, now: float | None = None) -> None:
        self.events_consumed += 1
        if self.active == SOURCE_LIVE:
            lag = (time.time() if now is None else now) - event.t
            self.lag_s_last = lag
            self.lag_s_max = max(self.lag_s_max, lag)
        notices = self.segmenter.feed(event)
        # feed() reports closes/starts that happen *before* this packet, and possibly (always last)
        # a max_packets close *after* it. Keep that order on the WebSocket.
        last = notices[-1] if notices else None
        split = (
            len(notices) - 1
            if isinstance(last, SegmentEnd) and last.segment.end_reason == END_MAX_PACKETS
            else len(notices)
        )
        for notice in notices[:split]:
            self._on_notice(notice, closed_at=event.t)
        self.broadcaster.add_packet(event)
        self._maybe_early()
        for notice in notices[split:]:
            self._on_notice(notice, closed_at=event.t)

    def tick(self, now: float) -> None:
        for notice in self.segmenter.tick(now - self.cfg.service.tick_lag_s):
            self._on_notice(notice, closed_at=now)
        if self.active == SOURCE_LIVE:
            self.recorder.on_tick(now)

    def clock(self) -> float | None:
        """`now` for the active source: the wall clock live, the virtual clock in replay."""
        if self.active == SOURCE_LIVE:
            return time.time()
        return self.replay.now() if self.replay is not None else None

    def _on_notice(self, notice: Notice, closed_at: float | None) -> None:
        if isinstance(notice, SegmentStart):
            self.recorder.on_segment_start(notice.seg_id, notice.t)
            pair = self.bank.active if self.bank else None
            self._bound = (notice.seg_id, pair) if pair else None
            self.broadcaster.publish(
                {"type": "segment_start", "seg_id": notice.seg_id, "t": notice.t}
            )
            return
        t0 = time.perf_counter()
        seg = notice.segment
        self.recorder.on_segment_end(seg, notice.kept, self.segmenter.version)
        self.broadcaster.publish(
            {
                "type": "segment_end",
                "seg_id": seg.seg_id,
                "kept": notice.kept,
                "start_t": seg.start_t,
                "n_packets": seg.n_packets,
                "bytes_out": seg.bytes_out,
                "bytes_in": seg.bytes_in,
                "duration_s": seg.duration_s,
                "cap_hit": seg.cap_hit,
                "end_reason": seg.end_reason,
                "segmenter_version": self.segmenter.version,
            }
        )
        bound, self._bound = self._bound, None
        if notice.kept and bound is not None and bound[0] == seg.seg_id:
            pair = bound[1]
            extra = {"cutoff_lag_ms": self._cutoff_lag_ms(seg, closed_at)}
            self._predict(pair, pair.final, seg.seg_id, seg.events, t0, extra)

    def _maybe_early(self) -> None:
        bound = self._bound
        if bound is None:
            return
        seg_id, pair = bound
        if self._early_done == seg_id or self.segmenter.current_seg_id != seg_id:
            return
        if self.segmenter.current_packets < pair.early_n:
            return
        t0 = time.perf_counter()
        self._early_done = seg_id
        self._predict(pair, pair.early, seg_id, self.segmenter.current_events()[: pair.early_n], t0)

    def _predict(
        self,
        pair: ModelPair,
        model: LoadedModel,
        seg_id: int,
        events: Sequence[PacketEvent],
        t0: float,
        extra: dict[str, Any] | None = None,
    ) -> None:
        try:
            out = model.predict(to_trace(events))
        except Exception:  # never let a model bug stop capture or segmentation
            log.exception("prediction failed (%s)", model.model_id)
            self.predictions["errors"] += 1
            return
        msg = {
            "type": "prediction",
            "seg_id": seg_id,
            "stage": model.stage,
            "n_packets": len(events),
            **out,
            "model_id": model.model_id,
            **pair.key.as_dict(),
            **(extra or {}),
        }
        msg["latency_ms"] = round((time.perf_counter() - t0) * 1e3, 3)
        self.predictions[model.stage] += 1
        self.broadcaster.publish(msg)

    def _cutoff_lag_ms(self, seg: Segment, closed_at: float | None) -> float | None:
        """How long after the segment's deadline the cut was made (None for caps by count and
        for segments finished by a source switch)."""
        if closed_at is None:
            return None
        sc = self.cfg.segmenter
        if seg.end_reason == END_GAP:
            deadline = seg.events[-1].t + sc.idle_gap_s
        elif seg.end_reason == END_MAX_DURATION:
            deadline = seg.start_t + sc.max_trace_s
        else:
            return None
        return round((closed_at - deadline) * 1e3, 3)

    async def _tick_loop(self) -> None:
        while True:
            await asyncio.sleep(self.cfg.service.tick_interval_s)
            now = self.clock()
            if now is not None:
                self.tick(now)

    async def _flush_loop(self) -> None:
        while True:
            await asyncio.sleep(self.cfg.service.ws_batch_interval_s)
            self.broadcaster.flush()

    def _fail(self, reason: object) -> None:
        if not self.fatal.done():
            if isinstance(reason, BaseException):
                self.fatal.set_exception(reason)
            else:
                self.fatal.set_result(reason)

    # --- control: model and source ----------------------------------------------------------

    def set_model(self, mode_tag: str, attacker: str, algo: str | None = None) -> dict[str, Any]:
        """Swap the active model pair; it applies from the next segment. Raises InferenceOff,
        or inference.UnknownModel (a KeyError) for a pair that isn't loaded."""
        if self.bank is None or not self.bank.pairs:
            raise InferenceOff("no models are loaded in this observer")
        if algo is None:
            cur = self.bank.active_key
            algo = cur.algo if cur else self.cfg.inference.default_model.algo
        pair = self.bank.select(ModelKey(mode_tag, attacker, algo))
        info = {**pair.key.as_dict(), "final": pair.final.model_id, "early": pair.early.model_id}
        self.broadcaster.publish({"type": "model", **info})
        log.info("model -> %s/%s/%s (from the next segment)", mode_tag, attacker, algo)
        return info

    def make_replay(
        self,
        playlist: Playlist,
        speed: float | None = None,
        loop: bool = False,
        gap_s: float | None = None,
    ) -> ReplaySource:
        rc = self.cfg.replay
        speed = rc.speed if speed is None else speed
        gap_s = rc.gap_s if gap_s is None else gap_s
        if not 0 < speed <= rc.max_speed:
            raise ValueError(f"speed must be in (0, {rc.max_speed}]")
        if gap_s <= self.cfg.segmenter.idle_gap_s:
            raise ValueError(f"gap_s must exceed the idle gap ({self.cfg.segmenter.idle_gap_s} s)")
        return ReplaySource(self.data_dir, playlist, speed, loop, gap_s, self._on_replay_item)

    async def set_source(self, kind: str, replay: ReplaySource | None = None) -> dict[str, Any]:
        """Switch the source feeding the pipeline (live, or a prepared replay)."""
        if kind not in SOURCES:
            raise ValueError(f"source must be one of {SOURCES}")
        if self.recorder.active is not None:
            raise SourceConflict(f"recording {self.recorder.active.trace_id} is in progress")
        if kind == SOURCE_LIVE and self.live is None:
            raise SourceConflict("this observer has no live capture (host-only replay)")
        if kind == SOURCE_REPLAY and replay is None:
            raise ValueError("a replay needs a playlist")
        await self._stop_replay()
        for notice in self.segmenter.finish():  # the open segment belongs to the old source
            self._on_notice(notice, closed_at=None)
        self.segmenter = Segmenter(self.cfg.segmenter, first_id=self.segmenter.next_id)
        self._bound = None
        self.active = kind
        self.broadcaster.source = kind
        if replay is not None:
            self.replay = replay
            await replay.start()
            self._replay_task = asyncio.create_task(self._consume_replay(replay))
        else:
            self.replay = None
        info = self.source_info()
        self.broadcaster.publish({"type": "source", **info})
        log.info("source -> %s", kind)
        return info

    async def _stop_replay(self) -> None:
        if self.replay is not None:
            await self.replay.close()
        if self._replay_task is not None:
            self._replay_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._replay_task
            self._replay_task = None

    def _on_replay_item(self, item: ReplayItem) -> None:
        """Announce a replayed trace just before its first packet. The previous trace's segment is
        cut first, at that packet's time: the same cut the packet itself would make (the replay
        gap exceeds the idle gap), so the stream reads end -> item -> start at any speed."""
        for notice in self.segmenter.tick(item.t):
            self._on_notice(notice, closed_at=item.t)
        self.broadcaster.publish({"type": "replay_item", **asdict(item)})

    # --- state ------------------------------------------------------------------------------

    @property
    def healthy(self) -> bool:
        if self.fatal.done():
            return False
        return self.live.capturing if self.live is not None else True

    @property
    def capturing(self) -> bool:
        return self.live is not None and self.live.capturing

    def idle_s(self, now: float | None = None) -> float | None:
        """Seconds since the last payload-carrying tunnel packet (or since capture started)."""
        if self.live is None:
            return None
        now = time.time() if now is None else now
        last = self.live.stats.last_packet_t or self.live.started_at
        return None if last is None else max(0.0, now - last)

    def source_info(self) -> dict[str, Any]:
        return {
            "kind": self.active,
            "live_available": self.live is not None,
            "replay": self.replay.describe() if self.replay is not None else None,
        }

    def model_info(self) -> dict[str, Any] | None:
        pair = self.bank.active if self.bank else None
        return pair.key.as_dict() if pair else None

    def hello(self) -> dict[str, Any]:
        return {
            "type": "hello",
            "source": self.active,
            "segmenter_version": self.segmenter.version,
            "model": self.model_info(),
        }

    def status(self) -> dict[str, Any]:
        now = time.time()
        active = self.recorder.active
        live = self.live
        return {
            "capturing": self.capturing,
            "iface": live.iface if live else None,
            "source": self.active,
            "now": now,
            "started_at": live.started_at if live else None,
            "idle_s": self.idle_s(now),
            "capture": live.stats.as_dict() if live else None,
            "events_consumed": self.events_consumed,
            "live_ignored": self.live_ignored,
            "pipeline_lag_s": {"last": self.lag_s_last, "max": self.lag_s_max},
            "segmenter": {**self.segmenter.stats(), **self.cfg.segmenter.model_dump()},
            "recording": active.as_dict() if active else None,
            "ws": {"clients": self.broadcaster.n_clients, "dropped": self.broadcaster.dropped},
            "replay": self.replay.describe() if self.replay else None,
            "model": self.model_info(),
            "models": self._loaded_ids(),
            "predictions": dict(self.predictions),
            "runtime": RUNTIME,
        }

    def _loaded_ids(self) -> list[str]:
        if self.bank is None:
            return []
        return [m.model_id for p in self.bank.pairs.values() for m in (p.final, p.early)]

    async def close(self) -> None:
        await self._stop_replay()
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        await self.recorder.close()
        if self.live is not None:
            await self.live.close()
