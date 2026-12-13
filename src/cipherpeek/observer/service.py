"""The observer service: consumes PacketEvents from the capture source (ARCHITECTURE §10).

Everything here sees only (t, direction, length). The capture source is the only component that
ever touched addresses, and it hands over nothing but PacketEvent.
"""

import asyncio
import logging
import time
from typing import Any

from cipherpeek.capture import TsharkSource
from cipherpeek.common.schema import PacketEvent
from cipherpeek.observer.config import ObserverConfig

log = logging.getLogger(__name__)

SOURCE_LIVE = "live"


class ObserverService:
    def __init__(self, cfg: ObserverConfig, source: TsharkSource | None = None) -> None:
        self.cfg = cfg
        self.source = source or TsharkSource(cfg.capture)
        self.fatal: asyncio.Future[object] = asyncio.get_running_loop().create_future()
        self._consumer: asyncio.Task[None] | None = None
        self.events_consumed = 0

    async def start(self) -> None:
        await self.source.start()
        self._consumer = asyncio.create_task(self._consume())

    async def _consume(self) -> None:
        try:
            async for event in self.source:
                self._on_event(event)
        except Exception as exc:  # a bug here must not leave a silent, half-dead observer
            log.exception("observer pipeline failed")
            if not self.fatal.done():
                self.fatal.set_exception(exc)
            return
        if self.source.failed and not self.fatal.done():
            self.fatal.set_result("capture ended")

    def _on_event(self, event: PacketEvent) -> None:
        self.events_consumed += 1

    @property
    def healthy(self) -> bool:
        return self.source.capturing and not self.fatal.done()

    def idle_s(self, now: float | None = None) -> float | None:
        """Seconds since the last payload-carrying tunnel packet (or since capture started)."""
        now = time.time() if now is None else now
        last = self.source.stats.last_packet_t or self.source.started_at
        return None if last is None else max(0.0, now - last)

    def status(self) -> dict[str, Any]:
        now = time.time()
        return {
            "capturing": self.source.capturing,
            "iface": self.source.iface,
            "source": SOURCE_LIVE,
            "now": now,
            "started_at": self.source.started_at,
            "idle_s": self.idle_s(now),
            "capture": self.source.stats.as_dict(),
            "events_consumed": self.events_consumed,
            "models": [],
        }

    async def close(self) -> None:
        await self.source.close()
        if self._consumer is not None:
            self._consumer.cancel()
