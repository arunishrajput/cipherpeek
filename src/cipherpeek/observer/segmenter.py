"""The one streaming page-load segmenter, shared by live use and training (ARCHITECTURE §9,
ADR-004).

Rules (configs/observer.yaml `segmenter`):
- A segment starts at the first packet ever, or at the first packet after >= `idle_gap_s` of
  silence.
- An open segment's deadline is min(last packet + idle_gap_s, start + max_trace_s). A packet or a
  `tick(now)` at or past the deadline closes it. The reason is whichever deadline came first:
  "gap", or "max_duration" (a cap hit). Packets at or after the deadline are not part of it.
- A segment also closes as soon as it holds `max_packets` packets ("max_packets", a cap hit).
- After a cap hit, packets are ignored until a packet arrives >= idle_gap_s after the previous
  one; that packet starts the next segment.
- Segments with fewer than `min_packets` packets are discarded as noise (`kept=False`).
- Packet times are clamped to be non-decreasing, so capture reorders can't make negative gaps.

`segment_batch` runs this same machine over a list, so batch == live by construction
(property-tested in tests/unit/test_segmenter.py). Every comparison uses the form
`t >= reference + limit` in both feed() and tick(), so float rounding can't make them disagree.

The version tag recorded with traces and models is `segmenter_version(cfg)`: SEGMENTER_VERSION
(the algorithm) plus a hash of the parameters, so changing a parameter changes the tag (CLAUDE.md
rule 3).
"""

import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum

from pydantic import PositiveFloat, PositiveInt, model_validator

from cipherpeek.common.config import StrictModel
from cipherpeek.common.schema import IN, OUT, PacketEvent

SEGMENTER_VERSION = "1"  # bump when the algorithm above changes

END_GAP = "gap"
END_MAX_DURATION = "max_duration"
END_MAX_PACKETS = "max_packets"
END_EOF = "eof"  # input ended (batch end, or observer shutdown) while a segment was open
CAP_REASONS = (END_MAX_DURATION, END_MAX_PACKETS)


class SegmenterConfig(StrictModel):
    idle_gap_s: PositiveFloat
    max_trace_s: PositiveFloat
    max_packets: PositiveInt
    min_packets: PositiveInt

    @model_validator(mode="after")
    def _consistent(self) -> "SegmenterConfig":
        if self.min_packets > self.max_packets:
            raise ValueError("min_packets must be <= max_packets")
        return self


def segmenter_version(cfg: SegmenterConfig) -> str:
    """'<SEGMENTER_VERSION>-<8 hex of sha256(canonical params)>'."""
    params = json.dumps(cfg.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return f"{SEGMENTER_VERSION}-{hashlib.sha256(params.encode()).hexdigest()[:8]}"


@dataclass(frozen=True, slots=True)
class Segment:
    seg_id: int
    events: tuple[PacketEvent, ...]
    cap_hit: bool
    end_reason: str

    @property
    def n_packets(self) -> int:
        return len(self.events)

    @property
    def start_t(self) -> float:
        return self.events[0].t

    @property
    def duration_s(self) -> float:
        return self.events[-1].t - self.events[0].t

    @property
    def bytes_out(self) -> int:
        return sum(e.length for e in self.events if e.direction == OUT)

    @property
    def bytes_in(self) -> int:
        return sum(e.length for e in self.events if e.direction == IN)


@dataclass(frozen=True, slots=True)
class SegmentStart:
    seg_id: int
    t: float


@dataclass(frozen=True, slots=True)
class SegmentEnd:
    segment: Segment
    kept: bool


Notice = SegmentStart | SegmentEnd


class State(Enum):
    IDLE = "idle"  # the next packet starts a segment
    IN_SEGMENT = "in_segment"
    WAIT_GAP = "wait_gap"  # after a cap hit: ignore packets until a gap >= idle_gap_s


class Segmenter:
    def __init__(self, cfg: SegmenterConfig, first_id: int = 0) -> None:
        """`first_id` numbers the first segment (the service keeps ids unique across a source
        switch, which starts a fresh machine); it doesn't affect any cut."""
        self.cfg = cfg
        self.version = segmenter_version(cfg)
        self.state = State.IDLE
        self._last_t: float | None = None
        self._start_t = 0.0
        self._events: list[PacketEvent] = []
        self._next_id = first_id
        self.kept = 0
        self.discarded = 0
        self.cap_hits = 0
        self.ignored = 0  # packets dropped while waiting for a gap after a cap hit
        self.clamped = 0  # packets whose time went backwards and was clamped

    # --- inputs -----------------------------------------------------------------------------

    def feed(self, event: PacketEvent) -> list[Notice]:
        out: list[Notice] = []
        t = event.t
        if self._last_t is not None and t < self._last_t:
            t = self._last_t
            event = PacketEvent(t, event.direction, event.length)
            self.clamped += 1
        if self.state is State.IN_SEGMENT and (reason := self._expired(t)):
            out.append(self._close(reason))
        if self.state is State.IDLE or (
            self.state is State.WAIT_GAP
            and self._last_t is not None
            and t >= self._last_t + self.cfg.idle_gap_s
        ):
            out.append(self._open(t))
        if self.state is State.IN_SEGMENT:
            self._events.append(event)
            if len(self._events) >= self.cfg.max_packets:
                out.append(self._close(END_MAX_PACKETS))
        else:
            self.ignored += 1
        self._last_t = t
        return out

    def tick(self, now: float) -> list[Notice]:
        """Close the open segment if `now` is past its deadline. In live use `now` must not be
        later than any packet still to be fed (the service ticks with a lag margin)."""
        if self.state is State.IN_SEGMENT and (reason := self._expired(now)):
            return [self._close(reason)]
        return []

    def finish(self) -> list[Notice]:
        """The input has ended: close an open segment with reason "eof"."""
        if self.state is State.IN_SEGMENT:
            return [self._close(END_EOF)]
        return []

    # --- state ------------------------------------------------------------------------------

    @property
    def current_packets(self) -> int:
        return len(self._events) if self.state is State.IN_SEGMENT else 0

    @property
    def current_start_t(self) -> float | None:
        return self._start_t if self.state is State.IN_SEGMENT else None

    @property
    def current_seg_id(self) -> int | None:
        return self._next_id - 1 if self.state is State.IN_SEGMENT else None

    @property
    def next_id(self) -> int:
        return self._next_id

    def current_events(self) -> tuple[PacketEvent, ...]:
        """The open segment's packets so far (a copy; empty when no segment is open). The live
        early prediction reads its first n packets from here."""
        return tuple(self._events) if self.state is State.IN_SEGMENT else ()

    def _expired(self, t: float) -> str | None:
        assert self._last_t is not None
        gap_deadline = self._last_t + self.cfg.idle_gap_s
        dur_deadline = self._start_t + self.cfg.max_trace_s
        if gap_deadline <= dur_deadline:
            return END_GAP if t >= gap_deadline else None
        return END_MAX_DURATION if t >= dur_deadline else None

    def _open(self, t: float) -> SegmentStart:
        seg_id, self._next_id = self._next_id, self._next_id + 1
        self.state = State.IN_SEGMENT
        self._start_t = t
        self._events = []
        return SegmentStart(seg_id, t)

    def _close(self, reason: str) -> SegmentEnd:
        cap_hit = reason in CAP_REASONS
        segment = Segment(self._next_id - 1, tuple(self._events), cap_hit, reason)
        kept = segment.n_packets >= self.cfg.min_packets
        self.kept += kept
        self.discarded += not kept
        self.cap_hits += cap_hit
        self._events = []
        self.state = State.WAIT_GAP if cap_hit else State.IDLE
        return SegmentEnd(segment, kept)

    def stats(self) -> dict[str, object]:
        return {
            "version": self.version,
            "state": self.state.value,
            "current_packets": self.current_packets,
            "current_start_t": self.current_start_t,
            "kept": self.kept,
            "discarded": self.discarded,
            "cap_hits": self.cap_hits,
            "ignored": self.ignored,
            "clamped": self.clamped,
        }


def run_segmenter(
    events: Iterable[PacketEvent], cfg: SegmenterConfig, end_t: float | None = None
) -> list[Notice]:
    """Every notice the streaming machine emits for `events` (then a tick at `end_t`, if given,
    then end of input)."""
    seg = Segmenter(cfg)
    out: list[Notice] = []
    for event in events:
        out += seg.feed(event)
    if end_t is not None:
        out += seg.tick(end_t)
    out += seg.finish()
    return out


def segment_batch(
    events: Iterable[PacketEvent], cfg: SegmenterConfig, end_t: float | None = None
) -> list[Segment]:
    """Kept segments of `events`, cut by the same machine the live observer runs."""
    return [
        n.segment for n in run_segmenter(events, cfg, end_t) if isinstance(n, SegmentEnd) and n.kept
    ]
