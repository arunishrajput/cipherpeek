"""The replay source (ARCHITECTURE §10, tasks 5.3–5.4): stored traces played through the same
pipeline as live capture, for the demo's fallback ladder (DEMO_RUNBOOK §4).

**Label-free.** A playlist is a list of data-dir-relative trace paths
(`traces/<env>/<mode_tag>/<round_id>/<trace_id>.parquet`). It names no site and the observer never
reads the index (THREAT_MODEL §5.6). Operator-side tools choose traces from the index and write
playlists (`cipherpeek demo playlist`).

**Clock.** Replayed packets carry virtual times: the first trace starts at 0.0 and each later one
starts `gap_s` after the previous trace's last packet, with the trace's own relative timing
inside. `gap_s` exceeds the segmenter's idle gap, so every trace becomes exactly one segment, as
when it was recorded (a capped trace closes on the gap instead of the cap, with the same packets).
Playback is paced on the wall clock at `speed` (1 = real time). `now()` is the virtual time that
has elapsed, but never later than the next packet still to be emitted, so the service's ticks can
close a segment on silence and can never close it before a packet that belongs to it (the same
invariant the live ticker keeps with its lag margin). Virtual times start at 0 rather than the
epoch so that trace-relative timing survives float rounding exactly enough to give the same cuts.
"""

import asyncio
import json
import logging
import math
import time
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, field_validator

from cipherpeek.common.config import StrictModel
from cipherpeek.common.schema import IN, OUT, PacketEvent
from cipherpeek.common.tracestore import parse_rel_path, read_trace

log = logging.getLogger(__name__)

PLAYLIST_VERSION = 1
YIELD_EVERY = 256  # when running behind schedule, still let other tasks run this often


class Playlist(StrictModel):
    """A replay playlist file: trace paths only, no labels."""

    playlist_version: Literal[1]
    items: tuple[str, ...] = Field(min_length=1)

    @field_validator("items")
    @classmethod
    def _trace_paths(cls, items: tuple[str, ...]) -> tuple[str, ...]:
        for item in items:
            if parse_rel_path(item).area != "traces":  # ValueError for anything unsafe
                raise ValueError(f"replay plays OK traces only (traces/...), got {item!r}")
        return items


def load_playlist(path: Path) -> Playlist:
    return Playlist.model_validate(json.loads(path.read_text(encoding="utf-8")))


def write_playlist(path: Path, items: Sequence[str]) -> Playlist:
    pl = Playlist(playlist_version=PLAYLIST_VERSION, items=tuple(items))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(pl.model_dump(), indent=2) + "\n", encoding="utf-8")
    return pl


@dataclass
class ReplayStats:
    packets_out: int = 0
    packets_in: int = 0
    bytes_out: int = 0
    bytes_in: int = 0
    traces_played: int = 0
    loops: int = 0
    last_packet_t: float | None = None  # virtual time of the last emitted packet

    def as_dict(self) -> dict[str, int | float | None]:
        return asdict(self)


@dataclass(frozen=True)
class ReplayItem:
    item: int  # position in the playlist (0-based)
    n_items: int
    loop: int  # 0 for the first pass
    trace_id: str  # opaque (the file name), so operator-side tools can join their own labels
    t: float  # virtual time of its first packet


class ReplaySource:
    """Async iterator of PacketEvent over a playlist; see the module docstring for the clock."""

    def __init__(
        self,
        data_dir: Path,
        playlist: Playlist,
        speed: float,
        loop: bool,
        gap_s: float,
        on_item: Callable[[ReplayItem], None] | None = None,
    ) -> None:
        if not (speed > 0 and math.isfinite(speed)):
            raise ValueError(f"speed must be a positive number, got {speed!r}")
        if gap_s <= 0:
            raise ValueError("gap_s must be positive")
        self.files = [data_dir / item for item in playlist.items]
        missing = [str(p.relative_to(data_dir)) for p in self.files if not p.is_file()]
        if missing:
            raise FileNotFoundError(f"{len(missing)} playlist trace(s) missing, e.g. {missing[0]}")
        self.items = playlist.items
        self.speed = speed
        self.loop = loop
        self.gap_s = gap_s
        self.on_item = on_item
        self.stats = ReplayStats()
        self.capturing = False  # "running" (the Source protocol's word)
        self.failed = False
        self.finished = False
        self.iface: str | None = None
        self.started_at: float | None = None
        self.current: ReplayItem | None = None
        self._w0 = 0.0  # monotonic wall time at virtual time 0
        self._next_t: float | None = 0.0  # virtual time of the next packet to emit

    # --- clock --------------------------------------------------------------------------------

    def _free_now(self) -> float:
        return (time.monotonic() - self._w0) * self.speed if self.capturing else 0.0

    def now(self) -> float:
        """Elapsed virtual time, capped at the next packet still to be emitted."""
        free = self._free_now()
        return free if self._next_t is None else min(free, self._next_t)

    # --- Source protocol ----------------------------------------------------------------------

    async def start(self) -> None:
        self._w0 = time.monotonic()
        self.started_at = time.time()
        self.capturing = True

    async def close(self) -> None:
        self.capturing = False

    def __aiter__(self) -> AsyncIterator[PacketEvent]:
        return self._iter()

    async def _iter(self) -> AsyncIterator[PacketEvent]:
        vt: float | None = None  # virtual time of the last emitted packet
        behind = 0
        loop = 0
        try:
            while self.capturing:
                for i, path in enumerate(self.files):
                    trace = await asyncio.to_thread(read_trace, path)
                    base = 0.0 if vt is None else vt + self.gap_s
                    self._next_t = base
                    announced = False
                    for t, d, n in zip(
                        trace["t"].tolist(),
                        trace["direction"].tolist(),
                        trace["length"].tolist(),
                        strict=True,
                    ):
                        target = base + t
                        self._next_t = target
                        delay = (target - self._free_now()) / self.speed
                        if delay > 0:
                            await asyncio.sleep(delay)
                            behind = 0
                        else:
                            behind += 1
                            if behind >= YIELD_EVERY:
                                await asyncio.sleep(0)
                                behind = 0
                        if not self.capturing:
                            return
                        if not announced:  # just before its first packet: after the previous
                            announced = True  # trace's segment was cut, before this one starts
                            self.current = ReplayItem(i, len(self.files), loop, path.stem, target)
                            if self.on_item is not None:
                                self.on_item(self.current)
                        vt = target
                        self._count(target, d, n)
                        yield PacketEvent(target, d, n)
                    self.stats.traces_played += 1
                if not self.loop:
                    break
                loop += 1
                self.stats.loops = loop
        finally:
            self._next_t = None  # nothing more will be emitted: the clock runs freely
            self.finished = True

    def _count(self, t: float, d: int, n: int) -> None:
        s = self.stats
        if d == OUT:
            s.packets_out += 1
            s.bytes_out += n
        elif d == IN:
            s.packets_in += 1
            s.bytes_in += n
        s.last_packet_t = t

    def describe(self) -> dict[str, Any]:
        return {
            "n_items": len(self.files),
            "speed": self.speed,
            "loop": self.loop,
            "gap_s": self.gap_s,
            "running": self.capturing and not self.finished,
            "finished": self.finished,
            "current": asdict(self.current) if self.current else None,
            "clock": self.now(),
            "stats": self.stats.as_dict(),
        }
