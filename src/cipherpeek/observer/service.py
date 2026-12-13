"""The observer service (ARCHITECTURE §10): capture source -> segmenter -> recorder + WebSocket.

Everything here sees only (t, direction, length). The capture source is the only component that
ever touched addresses, and it hands over nothing but PacketEvent.

Live cutoffs: a ticker calls `segmenter.tick(now - tick_lag_s)` every `tick_interval_s`, so a load
closes on silence without waiting for the next packet. The lag keeps the tick behind packets that
are still in the capture pipe, which is what keeps live cuts identical to batch cuts.
"""

import asyncio
import contextlib
import logging
import time
from collections.abc import AsyncIterator
from typing import Any, Protocol

from cipherpeek.capture import CaptureStats, TsharkSource
from cipherpeek.common import paths
from cipherpeek.common.schema import PacketEvent
from cipherpeek.observer.broadcast import Broadcaster
from cipherpeek.observer.config import ObserverConfig
from cipherpeek.observer.recorder import Recorder
from cipherpeek.observer.segmenter import (
    END_MAX_PACKETS,
    Notice,
    SegmentEnd,
    Segmenter,
    SegmentStart,
)

log = logging.getLogger(__name__)

SOURCE_LIVE = "live"


class Source(Protocol):
    stats: CaptureStats
    capturing: bool
    failed: bool
    iface: str | None
    started_at: float | None

    async def start(self) -> None: ...
    async def close(self) -> None: ...
    def __aiter__(self) -> AsyncIterator[PacketEvent]: ...


class ObserverService:
    def __init__(self, cfg: ObserverConfig, source: Source | None = None) -> None:
        self.cfg = cfg
        svc = cfg.service
        self.source: Source = source or TsharkSource(cfg.capture)
        self.segmenter = Segmenter(cfg.segmenter)
        self.recorder = Recorder(
            paths.resolve(svc.data_dir), svc.record_timeout_max_s, svc.record_history_max
        )
        self.broadcaster = Broadcaster(
            SOURCE_LIVE, svc.ws_batch_max_events, svc.ws_client_queue_max
        )
        self.fatal: asyncio.Future[object] = asyncio.get_running_loop().create_future()
        self._tasks: list[asyncio.Task[None]] = []
        self.events_consumed = 0
        # Capture-to-pipeline lag (wall clock at consume minus kernel capture time) of the most
        # recent event, and the largest seen. tick_lag_s must stay above it (ADR-004).
        self.lag_s_last: float | None = None
        self.lag_s_max = 0.0

    async def start(self) -> None:
        await self.source.start()
        self._tasks = [
            asyncio.create_task(self._consume()),
            asyncio.create_task(self._tick_loop()),
            asyncio.create_task(self._flush_loop()),
        ]
        log.info("observer running, segmenter %s", self.segmenter.version)

    # --- pipeline ---------------------------------------------------------------------------

    async def _consume(self) -> None:
        try:
            async for event in self.source:
                self.on_event(event)
        except Exception as exc:  # a bug here must not leave a silent, half-dead observer
            log.exception("observer pipeline failed")
            self._fail(exc)
            return
        if self.source.failed:
            self._fail("capture ended")

    def on_event(self, event: PacketEvent, now: float | None = None) -> None:
        self.events_consumed += 1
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
            self._on_notice(notice)
        self.broadcaster.add_packet(event)
        for notice in notices[split:]:
            self._on_notice(notice)

    def tick(self, now: float) -> None:
        for notice in self.segmenter.tick(now - self.cfg.service.tick_lag_s):
            self._on_notice(notice)
        self.recorder.on_tick(now)

    def _on_notice(self, notice: Notice) -> None:
        if isinstance(notice, SegmentStart):
            self.recorder.on_segment_start(notice.seg_id, notice.t)
            self.broadcaster.publish(
                {"type": "segment_start", "seg_id": notice.seg_id, "t": notice.t}
            )
            return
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

    async def _tick_loop(self) -> None:
        while True:
            await asyncio.sleep(self.cfg.service.tick_interval_s)
            self.tick(time.time())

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

    # --- state ------------------------------------------------------------------------------

    @property
    def healthy(self) -> bool:
        return self.source.capturing and not self.fatal.done()

    def idle_s(self, now: float | None = None) -> float | None:
        """Seconds since the last payload-carrying tunnel packet (or since capture started)."""
        now = time.time() if now is None else now
        last = self.source.stats.last_packet_t or self.source.started_at
        return None if last is None else max(0.0, now - last)

    def hello(self) -> dict[str, Any]:
        return {"type": "hello", "source": SOURCE_LIVE, "segmenter_version": self.segmenter.version}

    def status(self) -> dict[str, Any]:
        now = time.time()
        active = self.recorder.active
        return {
            "capturing": self.source.capturing,
            "iface": self.source.iface,
            "source": SOURCE_LIVE,
            "now": now,
            "started_at": self.source.started_at,
            "idle_s": self.idle_s(now),
            "capture": self.source.stats.as_dict(),
            "events_consumed": self.events_consumed,
            "pipeline_lag_s": {"last": self.lag_s_last, "max": self.lag_s_max},
            "segmenter": {**self.segmenter.stats(), **self.cfg.segmenter.model_dump()},
            "recording": active.as_dict() if active else None,
            "ws": {"clients": self.broadcaster.n_clients, "dropped": self.broadcaster.dropped},
            "models": [],
        }

    async def close(self) -> None:
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        await self.recorder.close()
        await self.source.close()
