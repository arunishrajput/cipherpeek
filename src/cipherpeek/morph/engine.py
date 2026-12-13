"""One direction of Mode 2: a slot schedule of cells carrying real bytes (ADR-007 points 2, 8, 9).

At the start of slot k (time k·slot from the page load's start) an end writes
`max(plan[k], forced)` cells for its direction, back to back:

- `plan[k]` = the global schedule before the decision, the template's cells after it (task 8.4).
- `forced` = the cells needed so that queued real bytes from slot k − d or earlier go now. That is
  the delay budget: a byte never waits more than d slots. Forced cells beyond the plan are the
  accounted overflow.
- **Regularized tail (task 8.6):** once the plan has ended, queued real data is carried by
  `tail_per_slot` cells per slot (constant rate). When the queue is empty, padding cells continue
  until the tail's cell count is a multiple of `quantum`; then the direction goes idle. Real data
  arriving later starts a new tail.

Cells are filled first-in first-out with the bytes that arrived before the slot start and padded
otherwise. Real bytes are never dropped or reordered, only delayed (property tests:
`tests/unit/test_simulate.py`). This module is pure; the simulator drives it from recorded traces
and the live policy (P9) runs the same rules on a slot timer.
"""

from dataclasses import dataclass

import numpy as np

from cipherpeek.morph.bursts import slot_of

SCHEDULED, FORCED, TAIL = 0, 1, 2  # cell kinds


@dataclass(frozen=True)
class DirectionRun:
    cell_slot: np.ndarray  # int64, slot of each cell (cells in order)
    cell_index: np.ndarray  # int64, position of the cell within its slot's burst
    carried: np.ndarray  # int64, real bytes inside each cell
    kind: np.ndarray  # int8, SCHEDULED | FORCED | TAIL
    delivered_slot: np.ndarray  # int64, per input event: slot whose cells carried its last byte
    real_bytes: int

    @property
    def n_cells(self) -> int:
        return len(self.carried)

    def count(self, kind: int) -> int:
        return int(np.sum(self.kind == kind))


def run_direction(
    t: np.ndarray,
    length: np.ndarray,
    plan: np.ndarray,
    slot_s: float,
    d: int,
    cell: int,
    tail_per_slot: int,
    quantum: int,
) -> DirectionRun:
    """Shape one direction's real events (times `t` in seconds from the load's start, sorted, and
    their byte `length`) with the per-slot cell `plan`."""
    if d < 1 or cell < 1 or tail_per_slot < 1 or quantum < 1:
        raise ValueError("d, cell, tail_per_slot and quantum must be >= 1")
    t = np.asarray(t, dtype=np.float64)
    length = np.asarray(length, dtype=np.int64)
    if len(t) and (np.any(np.diff(t) < 0) or t[0] < 0):
        raise ValueError("event times must be sorted and >= 0")
    plan = np.asarray(plan, dtype=np.int64)
    n_ev = len(t)
    j = slot_of(t, slot_s) if n_ev else np.zeros(0, dtype=np.int64)
    cum = np.concatenate([[0], np.cumsum(length)])  # cum[i] = bytes of events < i
    total = int(cum[-1])
    last_j = int(j[-1]) if n_ev else -1
    cell_slot: list[int] = []
    cell_index: list[int] = []
    carried: list[int] = []
    kind: list[int] = []
    delivered = np.full(n_ev, -1, dtype=np.int64)
    sent = 0  # real bytes sent so far
    p = 0  # first event not yet fully delivered
    tail_on, tail_count = False, 0
    k = 0
    L = len(plan)
    while True:
        avail = int(cum[np.searchsorted(j, k, side="left")]) - sent  # arrived before slot k
        due = max(0, int(cum[np.searchsorted(j, k - d, side="right")]) - sent)  # slot <= k-d
        if k >= L and avail > 0:
            tail_on = True
        if tail_on:
            if avail > 0:
                n_plan = tail_per_slot
            else:
                n_plan = min(tail_per_slot, (-tail_count) % quantum)
                if n_plan == 0:
                    tail_on = False
        else:
            n_plan = int(plan[k]) if k < L else 0
        need = -(-due // cell)
        n = max(n_plan, need)
        base_kind = TAIL if tail_on else SCHEDULED
        room = min(avail, n * cell)
        for i in range(n):
            c = min(cell, room)
            room -= c
            cell_slot.append(k)
            cell_index.append(i)
            carried.append(c)
            kind.append(base_kind if i < n_plan else FORCED)
            if c:
                sent += c
                while p < n_ev and cum[p + 1] <= sent:
                    delivered[p] = k
                    p += 1
        if tail_on:
            tail_count += n
        if k >= L and not tail_on and sent == total and k > last_j:
            break
        k += 1
    return DirectionRun(
        cell_slot=np.array(cell_slot, dtype=np.int64),
        cell_index=np.array(cell_index, dtype=np.int64),
        carried=np.array(carried, dtype=np.int64),
        kind=np.array(kind, dtype=np.int8),
        delivered_slot=delivered,
        real_bytes=total,
    )
