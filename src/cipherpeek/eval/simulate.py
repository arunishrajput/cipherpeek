"""Offline simulator: apply a defense to a recorded m0 trace (task 8.7, EXPERIMENTS §4, ADR-008).

Everything it outputs is **SIMULATED**. The simulator only adds padding, cells and delay. Real bytes
are carried first-in first-out per direction, never dropped or reordered, and in Mode 2 never held
longer than the delay budget (property tests: `tests/unit/test_simulate.py`).

**Mode 2** (`simulate_mode2`, ADR-007) runs the book's schedule per direction (`morph.engine`).
With `routing: destination` (the design) the load takes a random template of its site's set and
follows it from slot 0; the simulator knows the site as the live client knows the destination it
connects to. With `routing: trie` (the fallback for sites not in the book; an ablation here) it
follows the global schedule until `decide_ms`, then the template the trie picks from the client's
view of the real traffic so far.

**Mode 1** (`simulate_mode1`, for the validity check against live Mode 1) works per packet:
- each m0 packet of ℓ bytes carries a frame of ℓ − 22 bytes (one TLS record per packet), padded
  to the next bucket, so it leaves as bucket + 22 bytes at the same time;
- PAD packets of a random bucket follow a Poisson process at `pad_rate_hz` per direction while the
  tunnel is active (a real packet in either direction within `active_window_ms`), and are skipped
  within `busy_ms` after a real packet of the same direction (the live shaper skips cover while
  the transport still holds bytes).

**Approximations**, stated in every result file (`APPROXIMATIONS`):
1. One m0 packet is not one frame: Mode 0 frames up to 16 KB are split by TCP into packets. The
   simulators work on packets, and Mode 2 counts real bytes in m0 payload bytes (its own cell
   headers are not modelled).
2. Open loop: m0 arrival times are fixed, so a delayed request doesn't delay its response, and the
   simulated time overhead is a lower bound.
3. Mode 2 cells of a slot leave back to back at the slot start (`burst_gap_us` apart), up first.
4. Mode 2 template sync is instantaneous (live: one CONTROL message, P9).
"""

import hashlib
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from cipherpeek.common.schema import IN, OUT, TRACE_DTYPE
from cipherpeek.morph.build import Book, prefix_key
from cipherpeek.morph.engine import FORCED, SCHEDULED, TAIL, DirectionRun, run_direction
from cipherpeek.tunnel.config import Mode1Config

TLS_RECORD_OVERHEAD = 22  # bytes a TLS 1.3 record adds to its frame (ARCHITECTURE §5)
SIMULATED = "SIMULATED"
APPROXIMATIONS = [
    "packets, not frames: one m0 packet is not one frame (TCP splits Mode 0 frames up to 16 KB); "
    "Mode 1 treats each packet as one record of (length - 22) frame bytes, and Mode 2 counts real "
    "bytes in m0 payload bytes (its cell headers are not modelled)",
    "open loop: m0 arrival times are fixed, so a delayed request does not delay its response and "
    "the simulated time overhead is a lower bound",
    "Mode 2 cells of a slot leave back to back at the slot start (burst_gap_us apart), up first",
    "Mode 2 template sync is instantaneous (live: one CONTROL message inside TLS)",
    "Mode 2 destination routing uses the trace's site label, standing in for the destination the "
    "live client connects to (never on the wire); the attacker never sees it",
    "Mode 1 cover is skipped within busy_ms after a real packet of the same direction (stand-in "
    "for the live rule: no PAD while the transport holds unsent bytes)",
]


def _rebase(events: np.ndarray) -> np.ndarray:
    out = events[np.lexsort((-events["direction"], events["t"]))]  # by time, up first on ties
    out["t"] -= out["t"][0]
    return out


# --- Mode 2 ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Mode2Result:
    trace: np.ndarray  # the defended trace (TRACE_DTYPE, t from its first cell)
    template_id: str
    routed_set: int
    trie_depth: int  # symbols of the key the trie matched (-1: routed by destination)
    runs: tuple[DirectionRun, DirectionRun]  # up, down
    max_delay_s: float  # over every real event, from arrival to the slot start that carried it
    last_real_s: float  # the m0 trace's last event (from its first)
    last_delivery_s: float  # the slot start carrying the last real byte (from the m0 start)
    stats: dict[str, Any] = field(default_factory=dict)


def _events(
    run: DirectionRun, direction: int, slot_s: float, gap_s: float, cell: int
) -> np.ndarray:
    ev = np.zeros(run.n_cells, dtype=TRACE_DTYPE)
    ev["t"] = run.cell_slot * slot_s + run.cell_index * gap_s
    ev["direction"] = direction
    ev["length"] = cell
    return ev


def nonce_for(trace_id: str, seed: int) -> str:
    """The simulator's stand-in for a live session nonce: fixed per (trace, seed)."""
    return hashlib.sha256(f"{seed}:{trace_id}".encode()).hexdigest()[:16]


def simulate_mode2(
    trace: np.ndarray, book: Book, nonce: str, true_set: int | None = None
) -> Mode2Result:
    """Shape one m0 trace with `book`. `true_set` (the destination's set) is used by destination
    routing."""
    p = book.params
    by_trie = p.routing == "trie"
    if by_trie:
        tid, depth = book.route(prefix_key(trace, book.global_plan[1], p), nonce)
    else:
        if true_set is None:
            raise ValueError("destination routing needs the destination's set")
        tid, depth = book.pick_in_set(true_set, nonce), -1
    runs = []
    max_delay, last_delivery = 0.0, 0.0
    for row, direction in enumerate((OUT, IN)):
        m = trace["direction"] == direction
        t, length = trace["t"][m], trace["length"][m].astype(np.int64)
        run = run_direction(
            t,
            length,
            book.plan(tid, row, by_trie),
            p.slot_s,
            p.d,
            p.cell_wire,
            p.tail_per_slot(row),
            p.tail.quantum,
        )
        if len(t):
            delivered = run.delivered_slot * p.slot_s
            max_delay = max(max_delay, float(np.max(delivered - t)))
            last_delivery = max(last_delivery, float(delivered[-1]))
        runs.append(run)
    gap = p.burst_gap_us / 1e6
    cells = np.concatenate(
        [_events(r, d, p.slot_s, gap, p.cell_wire) for r, d in zip(runs, (OUT, IN), strict=True)]
    )
    up, down = runs
    stats = {
        "cells": {"up": up.n_cells, "down": down.n_cells},
        "scheduled": {"up": up.count(SCHEDULED), "down": down.count(SCHEDULED)},
        "forced": {"up": up.count(FORCED), "down": down.count(FORCED)},
        "tail": {"up": up.count(TAIL), "down": down.count(TAIL)},
        "real_bytes": {"up": up.real_bytes, "down": down.real_bytes},
    }
    return Mode2Result(
        trace=_rebase(cells),
        template_id=tid,
        routed_set=book.template_set[tid],
        trie_depth=depth,
        runs=(up, down),
        max_delay_s=max_delay,
        last_real_s=float(trace["t"][-1]),
        last_delivery_s=last_delivery,
        stats=stats,
    )


# --- Mode 1 ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Mode1Result:
    trace: np.ndarray
    real_packets: int
    pad_packets: dict[str, int]  # PAD packets per direction ("up"/"down")
    real_padded_bytes: int  # wire bytes of the padded real packets


def _bucket_wire(length: np.ndarray, buckets: tuple[int, ...]) -> np.ndarray:
    frame = np.maximum(length.astype(np.int64) - TLS_RECORD_OVERHEAD, 1)
    b = np.asarray(buckets, dtype=np.int64)
    idx = np.searchsorted(b, frame, side="left")
    if np.any(idx >= len(b)):
        raise ValueError("an m0 packet carries more than the largest bucket")
    return b[idx] + TLS_RECORD_OVERHEAD


def _active_intervals(t: np.ndarray, window_s: float) -> np.ndarray:
    """Merged [start, end) intervals covering window_s after each event."""
    starts, ends = t, t + window_s
    out = []
    s, e = float(starts[0]), float(ends[0])
    for a, b in zip(starts[1:].tolist(), ends[1:].tolist(), strict=True):
        if a <= e:
            e = max(e, b)
        else:
            out.append((s, e))
            s, e = a, b
    out.append((s, e))
    return np.array(out, dtype=np.float64)


def simulate_mode1(
    trace: np.ndarray, cfg: Mode1Config, rng: np.random.Generator, busy_ms: float
) -> Mode1Result:
    real = trace.copy()
    real["length"] = _bucket_wire(trace["length"], cfg.buckets)
    window = cfg.active_window_ms / 1000
    spans = _active_intervals(trace["t"], window)
    pads = []
    counts = {}
    for direction, name in ((OUT, "up"), (IN, "down")):
        times = []
        for s, e in spans:
            n = rng.poisson(cfg.pad_rate_hz * (e - s))
            times.append(np.sort(rng.uniform(s, e, n)))
        tt = np.concatenate(times) if times else np.zeros(0)
        own = np.sort(trace["t"][trace["direction"] == direction])
        if len(own) and len(tt):
            i = np.searchsorted(own, tt, side="right") - 1
            prev = np.where(i >= 0, own[np.clip(i, 0, None)], -np.inf)
            tt = tt[tt - prev > busy_ms / 1000]
        ev = np.zeros(len(tt), dtype=TRACE_DTYPE)
        ev["t"], ev["direction"] = tt, direction
        ev["length"] = rng.choice(np.asarray(cfg.buckets), len(tt)) + TLS_RECORD_OVERHEAD
        pads.append(ev)
        counts[name] = len(tt)
    out = np.concatenate([real, *pads])
    out = out[np.argsort(out["t"], kind="stable")]
    out["t"] -= out["t"][0]
    return Mode1Result(out, len(trace), counts, int(real["length"].sum()))
