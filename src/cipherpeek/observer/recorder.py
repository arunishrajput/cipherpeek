"""Armed recording (ARCHITECTURE §9–§10, DATASET.md §2): the collector arms the observer with an
opaque trace id and path, and the observer writes the next complete segment there.

Only a segment that *starts* after arming is recorded, so a load already in progress can't leak
into the trace. Discarded (too short) segments are skipped and the recording stays armed. If no
segment starts within `timeout_s`, the recording times out. No labels are involved: the observer
never learns which site a trace belongs to (THREAT_MODEL §5.6).
"""

import asyncio
import logging
import time
from collections import OrderedDict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from cipherpeek.common.tracestore import parse_rel_path, write_events
from cipherpeek.observer.segmenter import Segment

log = logging.getLogger(__name__)

ARMED, RECORDING, WRITING, DONE, TIMEOUT, ERROR = (
    "armed",
    "recording",
    "writing",
    "done",
    "timeout",
    "error",
)
FINAL_STATES = (DONE, TIMEOUT, ERROR)


class RecordConflict(Exception):
    pass


@dataclass
class Recording:
    trace_id: str
    rel_path: str
    timeout_s: float
    armed_at: float
    state: str = ARMED
    seg_id: int | None = None
    started_at: float | None = None  # capture time of the segment's first packet
    finished_at: float | None = None
    n_packets: int | None = None
    bytes_out: int | None = None
    bytes_in: int | None = None
    duration_s: float | None = None
    cap_hit: bool | None = None
    end_reason: str | None = None
    segmenter_version: str | None = None
    skipped_short: int = 0  # discarded segments seen while armed
    error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class Recorder:
    def __init__(self, data_dir: Path, timeout_max_s: float, history_max: int) -> None:
        self.data_dir = data_dir
        self.timeout_max_s = timeout_max_s
        self.history_max = history_max
        self.active: Recording | None = None
        self.history: OrderedDict[str, Recording] = OrderedDict()
        self._writes: set[asyncio.Task[None]] = set()

    def arm(self, trace_id: str, rel_path: str, timeout_s: float, now: float) -> Recording:
        parsed = parse_rel_path(rel_path)  # ValueError for anything unsafe
        if parsed.trace_id != trace_id:
            raise ValueError("rel_path must end in <trace_id>.parquet")
        if not 0 < timeout_s <= self.timeout_max_s:
            raise ValueError(f"timeout_s must be in (0, {self.timeout_max_s}]")
        if self.active is not None:
            raise RecordConflict(f"recording {self.active.trace_id} is still {self.active.state}")
        if trace_id in self.history:
            raise RecordConflict(f"trace_id {trace_id} was already used")
        if (self.data_dir / parsed.rel_path).exists():
            raise RecordConflict(f"{parsed.rel_path} already exists")
        rec = Recording(trace_id, str(parsed.rel_path), timeout_s, armed_at=now)
        self.active = rec
        self.history[trace_id] = rec
        while len(self.history) > self.history_max:
            self.history.popitem(last=False)
        return rec

    def get(self, trace_id: str) -> Recording | None:
        return self.history.get(trace_id)

    # --- segmenter notices ------------------------------------------------------------------

    def on_segment_start(self, seg_id: int, t: float) -> None:
        rec = self.active
        if rec is not None and rec.state == ARMED and t >= rec.armed_at:
            rec.state, rec.seg_id, rec.started_at = RECORDING, seg_id, t

    def on_segment_end(self, segment: Segment, kept: bool, segmenter_version: str) -> None:
        rec = self.active
        if rec is None or rec.state != RECORDING or rec.seg_id != segment.seg_id:
            return
        if not kept:
            rec.state, rec.seg_id, rec.started_at = ARMED, None, None
            rec.skipped_short += 1
            return
        rec.state = WRITING
        rec.n_packets = segment.n_packets
        rec.bytes_out, rec.bytes_in = segment.bytes_out, segment.bytes_in
        rec.duration_s = segment.duration_s
        rec.cap_hit, rec.end_reason = segment.cap_hit, segment.end_reason
        rec.segmenter_version = segmenter_version
        task = asyncio.create_task(self._write(rec, segment))
        self._writes.add(task)
        task.add_done_callback(self._writes.discard)

    def on_tick(self, now: float) -> None:
        rec = self.active
        if rec is not None and rec.state == ARMED and now - rec.armed_at >= rec.timeout_s:
            rec.state, rec.finished_at = TIMEOUT, now
            self.active = None

    async def _write(self, rec: Recording, segment: Segment) -> None:
        try:
            await asyncio.to_thread(write_events, self.data_dir / rec.rel_path, segment.events)
            rec.state = DONE
        except Exception as exc:
            log.exception("writing trace %s failed", rec.trace_id)
            rec.state, rec.error = ERROR, type(exc).__name__
        rec.finished_at = time.time()
        if self.active is rec:
            self.active = None

    async def close(self) -> None:
        if self._writes:
            await asyncio.gather(*self._writes, return_exceptions=True)
