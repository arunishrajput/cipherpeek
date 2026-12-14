"""Mode 2 live: one end's slot scheduler for one tunnel session (ARCHITECTURE §6.6, ADR-007,
ADR-017).

It runs the rules of `cipherpeek.morph.engine` on the live clock, for the direction this end sends
(client: up, exit: down):

- A *load* has a clock `t0` and a plan (cells per slot). Slot k starts at `t0 + k·slot`.
- At the start of slot k the end writes `plan[k]` cells, filled first-in first-out with the frames
  that were queued *before* the slot started, and padded otherwise.
- **Forced cells:** after the plan's cells, while the oldest queued frame has waited since slot
  k − d or earlier (it would otherwise wait longer than the delay budget D = d slots), one more
  cell goes out. No real byte waits longer than D unless the timer itself runs late.
- **Regularized tail:** once the plan has ended, queued frames are carried by `tail_per_slot`
  cells per slot; when the queue is empty, padding cells continue until the tail's cell count is
  a multiple of `quantum`. Then the end goes idle; a later frame starts a new tail on the same
  slot grid. A frame queued when no load exists starts a tail-only load at once.
- While a load routed by the trie waits for its decision (`awaiting`), the plan's end does not
  start the tail; the timer keeps running so forced cells still meet the budget.

**Cells.** Every cell is exactly `cell` bytes of frames (1426 B = one 1448 B TLS record = one full
TCP segment, ARCHITECTURE §5). A cell holds whole frames back to back; a DATA frame that does not
fit is split (FIN stays on the last piece); the last frame of the cell carries the remaining bytes
as padding (`pad_len`, verified and stripped by the receiver), and an empty cell is one PAD frame.
So the receiver's frame decoder needs nothing new, and real data is never dropped or reordered.

This module is pure: it is driven with explicit times (`enqueue(frame, now)`, `tick(now)`), so it
is tested without sockets or event loops (`tests/unit/test_morphing.py`).
"""

import dataclasses
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

from cipherpeek.morph.engine import FORCED, SCHEDULED, TAIL
from cipherpeek.tunnel.framing import HEADER_LEN, Frame, FrameType

EMPTY_PLAN = np.zeros(0, dtype=np.int64)
KIND_NAMES = {SCHEDULED: "scheduled", FORCED: "forced", TAIL: "tail"}


@dataclass
class _Queued:
    t: float  # when the frame reached the shaper
    frame: Frame  # what is still to send (the rest of a DATA frame after a split)


@dataclass(frozen=True)
class Cell:
    frames: tuple[Frame, ...]  # exactly `cell` bytes in total
    kind: int  # SCHEDULED | FORCED | TAIL
    slot: int
    delays: tuple[float, ...]  # hold time (s) of every frame whose last byte is in this cell

    @property
    def wire_len(self) -> int:
        return sum(f.wire_len for f in self.frames)


@dataclass
class Load:
    """One page load at this end: its clock, plan and progress."""

    t0: float
    plan: np.ndarray  # cells per slot, from slot 0 of this load's clock
    number: int = 0  # the client's load counter (0 = a tail-only load, no template)
    template: str | None = None
    routed: str = "tail"  # destination | trie | tail
    awaiting: bool = False  # trie routing: the plan beyond the decision slot is not known yet
    awaiting_until: int = 0  # give up waiting (plan ended) after this slot
    k: int = 0  # next slot to process
    tail_on: bool = False
    tail_count: int = 0
    cells: dict[str, int] = field(default_factory=lambda: dict.fromkeys(KIND_NAMES.values(), 0))
    max_delay_s: float = 0.0

    def view(self) -> dict:
        return {
            "load": self.number,
            "template": self.template,
            "routed": self.routed,
            "slot": self.k,
            "plan_slots": len(self.plan),
            "awaiting": self.awaiting,
            "tail_on": self.tail_on,
            "cells": dict(self.cells),
            "max_delay_ms": round(self.max_delay_s * 1000, 3),
        }


class SlotScheduler:
    def __init__(self, *, cell: int, slot_s: float, d: int, tail_per_slot: int, quantum: int):
        if cell <= HEADER_LEN or slot_s <= 0 or d < 1 or tail_per_slot < 1 or quantum < 1:
            raise ValueError("bad scheduler parameters")
        self.cell = cell
        self.slot_s = slot_s
        self.d = d
        self.tail_per_slot = tail_per_slot
        self.quantum = quantum
        self.pending: deque[_Queued] = deque()
        self.load: Load | None = None
        self.on_slot: Callable[[Load, int, float], None] | None = None  # before slot k's cells

    # --- input ---------------------------------------------------------------------------------
    def enqueue(self, frame: Frame, now: float) -> None:
        if frame.pad_len:
            raise ValueError("queued frames carry no padding (cells add it)")
        if frame.type is not FrameType.DATA and frame.wire_len > self.cell:
            raise ValueError(f"a {frame.type.name} frame larger than one cell can't be sent")
        if self.load is None:
            self.load = Load(t0=now, plan=EMPTY_PLAN)  # a tail-only load on its own clock
        elif self.next_deadline() is None:
            self._skip_idle_slots(now)
        self.pending.append(_Queued(now, frame))

    def push_front(self, frame: Frame, t: float) -> None:
        """Queue `frame` ahead of everything else (a CONTROL message that must go first)."""
        self.pending.appendleft(_Queued(t, frame))

    def start(
        self,
        now: float,
        plan: np.ndarray,
        *,
        number: int,
        template: str | None,
        routed: str,
        awaiting: bool = False,
    ) -> Load:
        """A new load: a fresh clock from `now`. Frames already queued are carried over."""
        self.load = Load(
            t0=now,
            plan=np.asarray(plan, dtype=np.int64),
            number=number,
            template=template,
            routed=routed,
            awaiting=awaiting,
            awaiting_until=len(plan) + self.d,
        )
        return self.load

    def decide(self, plan: np.ndarray, template: str) -> None:
        """The trie's decision for the current load: its plan from now on (absolute slots)."""
        assert self.load is not None
        self.load.plan = np.asarray(plan, dtype=np.int64)
        self.load.template = template
        self.load.awaiting = False

    def drain(self) -> list[tuple[float, Frame]]:
        """Everything still queued, in order (a switch away from Mode 2 sends it at once)."""
        out = [(q.t, q.frame) for q in self.pending]
        self.pending.clear()
        self.load = None
        return out

    # --- the clock -----------------------------------------------------------------------------
    def _active(self, load: Load) -> bool:
        return bool(load.k < len(load.plan) or load.awaiting or load.tail_on or self.pending)

    def next_deadline(self) -> float | None:
        """Start time of the next slot to process; None while idle (nothing to send or play)."""
        load = self.load
        if load is None or not self._active(load):
            return None
        return load.t0 + load.k * self.slot_s

    def _skip_idle_slots(self, now: float) -> None:
        """Idle: the slots up to `now` would send nothing, so the next one is the first after it."""
        load = self.load
        assert load is not None
        load.k = max(load.k, int(np.floor((now - load.t0) / self.slot_s)) + 1)

    def tick(self, now: float) -> list[Cell]:
        """The cells of every slot that has started by `now`, in order."""
        out: list[Cell] = []
        while (dl := self.next_deadline()) is not None and dl <= now:
            load = self.load
            assert load is not None
            out.extend(self._slot(load, now))
            load.k += 1
        return out

    def _slot(self, load: Load, now: float) -> list[Cell]:
        k = load.k
        start = load.t0 + k * self.slot_s
        if self.on_slot is not None:
            self.on_slot(load, k, start)
        if load.awaiting and k > load.awaiting_until:
            load.awaiting = False  # the decision never came: the plan has ended
        due_before = start - (self.d - 1) * self.slot_s  # queued in slot k - d or earlier
        has_avail = bool(self.pending) and self.pending[0].t < start
        if k >= len(load.plan) and not load.awaiting and has_avail:
            load.tail_on = True
        if load.tail_on:
            if has_avail:
                n_plan = self.tail_per_slot
            else:
                n_plan = min(self.tail_per_slot, (-load.tail_count) % self.quantum)
                if n_plan == 0:
                    load.tail_on = False
        else:
            n_plan = int(load.plan[k]) if k < len(load.plan) else 0
        base = TAIL if load.tail_on else SCHEDULED
        cells = [self._fill(start, now, k, base) for _ in range(n_plan)]
        while self.pending and self.pending[0].t < due_before:
            cells.append(self._fill(start, now, k, FORCED))
        if load.tail_on:
            load.tail_count += len(cells)
        for c in cells:
            load.cells[KIND_NAMES[c.kind]] += 1
            if c.delays:
                load.max_delay_s = max(load.max_delay_s, *c.delays)
        return cells

    def _fill(self, start: float, now: float, k: int, kind: int) -> Cell:
        """One cell: queued frames that arrived before `start`, first in first out, then padding."""
        cap = self.cell
        frames: list[Frame] = []
        delays: list[float] = []
        used = 0
        while self.pending:
            q = self.pending[0]
            if q.t >= start:
                break  # arrived after this slot started: the next slot carries it
            f, room = q.frame, cap - used
            if f.wire_len <= room:
                frames.append(f)
                delays.append(now - q.t)
                used += f.wire_len
                self.pending.popleft()
                if used == cap:
                    break
                continue
            if f.type is FrameType.DATA and room > HEADER_LEN:  # split: the rest waits
                n = room - HEADER_LEN
                frames.append(Frame(FrameType.DATA, f.stream_id, f.payload[:n]))
                q.frame = Frame(FrameType.DATA, f.stream_id, f.payload[n:], f.flags)
                used = cap
            break
        pad = cap - used
        if not frames:
            frames.append(Frame(FrameType.PAD, 0, pad_len=cap - HEADER_LEN))
        elif pad:
            frames[-1] = dataclasses.replace(frames[-1], pad_len=frames[-1].pad_len + pad)
        return Cell(tuple(frames), kind, k, tuple(delays))


def is_load_start(frame: Frame) -> bool:
    """Only a new stream (OPEN) can start a page load. Data on a stream that already exists
    rides the running template or the tail: a browser's close burst (TLS close alerts, FIN) after
    the quiet gap must not start a whole new template. Every page load of a fresh browser (the
    collector, the demo) opens new streams."""
    return frame.type is FrameType.OPEN


__all__ = ["EMPTY_PLAN", "Cell", "Load", "SlotScheduler", "is_load_start"]
