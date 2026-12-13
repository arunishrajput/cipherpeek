"""Trace representations for Mode 2 (task 8.2, ADR-007).

All functions are pure and take 3-column event arrays (`t`, `direction`, `length`, the trace dtype),
sorted by `t`. `t` need not start at 0 here (a client view before the decision is a slice).

- **Bursts:** maximal runs of consecutive same-direction events, with their packet count, bytes and
  first/last time. `to_bursts` and `from_bursts` convert both ways; the round trip is exact for
  bursts that came from `to_bursts`.
- **Slots:** `slot_of` bins times into schedule slots; `slot_bytes` sums one direction's bytes per
  slot.
- **Demand under a delay budget of d slots:** `demand(b, d, cell)[k]` = ceil(W(k) / (d·cell)) with
  W(k) the bytes of slots k−d .. k−1. Sending at least that many cells at every slot start serves
  each slot's bytes evenly over the next d slots, so no byte waits longer than d slots, and FIFO
  (earliest deadline first for equal deadlines) is at least as good.
- **Prefix normalization:** `prefix_symbols` turns events into the trie key: one symbol per
  direction run, `direction × (1 + bucket)`, bucket = 0 below `base_bytes`, else
  1 + floor(log2(bytes / base_bytes)), clipped at `max_bucket`. Bytes rather than packet counts,
  because TCP splits our frames into a varying number of packets.
"""

import math
from dataclasses import dataclass

import numpy as np

from cipherpeek.common.schema import DIRECTIONS, OUT, TRACE_DTYPE


@dataclass(frozen=True, slots=True)
class Burst:
    direction: int  # OUT (+1) or IN (-1)
    packets: int
    bytes: int
    t_start: float
    t_end: float


def to_bursts(events: np.ndarray) -> list[Burst]:
    """Maximal same-direction runs of `events`, in order."""
    if len(events) == 0:
        return []
    d = events["direction"]
    cuts = np.flatnonzero(d[1:] != d[:-1]) + 1
    starts = np.concatenate([[0], cuts])
    ends = np.concatenate([cuts, [len(events)]])
    out = []
    for s, e in zip(starts.tolist(), ends.tolist(), strict=True):
        out.append(
            Burst(
                direction=int(d[s]),
                packets=e - s,
                bytes=int(events["length"][s:e].sum()),
                t_start=float(events["t"][s]),
                t_end=float(events["t"][e - 1]),
            )
        )
    return out


def from_bursts(bursts: list[Burst]) -> np.ndarray:
    """Events for `bursts`: each burst's bytes split as evenly as possible over its packets, at
    evenly spaced times from t_start to t_end. Needs packets >= 1 and bytes >= packets."""
    rows: list[tuple[float, int, int]] = []
    for b in bursts:
        if b.direction not in DIRECTIONS or b.packets < 1 or b.bytes < b.packets:
            raise ValueError(f"not a valid burst: {b}")
        base, extra = divmod(b.bytes, b.packets)
        times = np.linspace(b.t_start, b.t_end, b.packets) if b.packets > 1 else [b.t_start]
        for i, t in enumerate(times):
            rows.append((float(t), b.direction, base + (1 if i < extra else 0)))
    return np.array(rows, dtype=TRACE_DTYPE)


def slot_of(t: np.ndarray | float, slot_s: float) -> np.ndarray:
    """Schedule slot of each time (slot k covers [k·slot, (k+1)·slot))."""
    return np.floor(np.asarray(t, dtype=np.float64) / slot_s).astype(np.int64)


def slot_bytes(events: np.ndarray, direction: int, slot_s: float, n_slots: int) -> np.ndarray:
    """Bytes of `direction` arriving in each of the first `n_slots` slots (int64)."""
    m = events["direction"] == direction
    j = slot_of(events["t"][m], slot_s)
    if len(j) and int(j.max()) >= n_slots:
        raise ValueError(f"an event falls in slot {int(j.max())} >= n_slots {n_slots}")
    return np.bincount(j, weights=events["length"][m], minlength=n_slots).astype(np.int64)


def demand(b: np.ndarray, d: int, cell: int) -> np.ndarray:
    """Cells per slot that serve the per-slot bytes `b` within a delay of `d` slots (see module
    docstring). Same length as `b`; integer arithmetic only."""
    if d < 1:
        raise ValueError("d must be >= 1 slot")
    c = np.concatenate([[0], np.cumsum(np.asarray(b, dtype=np.int64))])
    k = np.arange(len(b))
    window = c[k] - c[np.clip(k - d, 0, None)]
    q = d * cell
    return (window + q - 1) // q


def trace_demand(events: np.ndarray, slot_s: float, d: int, cell: int) -> np.ndarray:
    """(2, n) demand of a trace, row 0 = up (OUT), row 1 = down (IN). n = last event's slot + d + 1,
    so every byte's whole window is covered."""
    last = int(slot_of(events["t"][-1], slot_s)) if len(events) else 0
    n = last + d + 1
    return np.stack(
        [demand(slot_bytes(events, direction, slot_s, n), d, cell) for direction in (OUT, -OUT)]
    )


def bucket(n_bytes: int, base_bytes: int, max_bucket: int) -> int:
    if n_bytes < base_bytes:
        return 0
    return min(max_bucket, int(math.floor(math.log2(n_bytes / base_bytes))) + 1)


def prefix_symbols(
    events: np.ndarray, base_bytes: int, max_bucket: int, max_symbols: int
) -> tuple[int, ...]:
    """The normalized direction prefix of `events` (the trie key), at most `max_symbols` long."""
    return tuple(
        b.direction * (1 + bucket(b.bytes, base_bytes, max_bucket))
        for b in to_bursts(events)[:max_symbols]
    )


def pad_to(a: np.ndarray, n: int) -> np.ndarray:
    """Right-pad the last axis of `a` with zeros to length `n` (or keep it if longer)."""
    if a.shape[-1] >= n:
        return a
    width = [(0, 0)] * (a.ndim - 1) + [(0, n - a.shape[-1])]
    return np.pad(a, width)
