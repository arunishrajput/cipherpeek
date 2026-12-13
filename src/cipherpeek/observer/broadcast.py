"""Fan-out of observer messages to WebSocket clients (ARCHITECTURE §10).

Every message carries `type` and `source`. Packet events are batched as [t, direction, length]
triples; segment messages flush the pending batch first, so clients see packets and segment
boundaries in their true order. A client that falls behind loses messages (counted) instead of
slowing the pipeline.
"""

import asyncio
import json
from typing import Any

from cipherpeek.common.schema import PacketEvent

T_DECIMALS = 6  # microseconds: the capture clock's useful resolution


class Broadcaster:
    def __init__(self, source: str, batch_max_events: int, client_queue_max: int) -> None:
        self.source = source
        self.batch_max_events = batch_max_events
        self.client_queue_max = client_queue_max
        self._clients: set[asyncio.Queue[str]] = set()
        self._batch: list[list[float | int]] = []
        self.dropped = 0  # messages not delivered to a slow client

    @property
    def n_clients(self) -> int:
        return len(self._clients)

    def subscribe(self) -> asyncio.Queue[str]:
        queue: asyncio.Queue[str] = asyncio.Queue(self.client_queue_max)
        self._clients.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[str]) -> None:
        self._clients.discard(queue)

    def add_packet(self, event: PacketEvent) -> None:
        if not self._clients:
            return
        self._batch.append([round(event.t, T_DECIMALS), event.direction, event.length])
        if len(self._batch) >= self.batch_max_events:
            self.flush()

    def flush(self) -> None:
        if self._batch:
            batch, self._batch = self._batch, []
            self._send({"type": "packets", "events": batch})

    def publish(self, msg: dict[str, Any]) -> None:
        self.flush()
        self._send(msg)

    def _send(self, msg: dict[str, Any]) -> None:
        text = json.dumps({**msg, "source": self.source}, separators=(",", ":"))
        for queue in self._clients:
            try:
                queue.put_nowait(text)
            except asyncio.QueueFull:
                self.dropped += 1
