"""The observer's only data type and the trace schema (docs/THREAT_MODEL.md §4–§5, ARCHITECTURE §8).

`PacketEvent` is the only type that crosses the capture boundary: when a packet was seen, which
way it went, and how many TCP payload bytes it carried. Nothing else about a packet exists past
the capture parser.

A stored trace is a numpy structured array of `TRACE_DTYPE` (exactly `TRACE_COLUMNS`), with `t` in
seconds since the trace's first packet.
"""

from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np

OUT = 1  # client -> exit (the user's side sending)
IN = -1  # exit -> client
DIRECTIONS = (OUT, IN)

TRACE_COLUMNS = ("t", "direction", "length")
TRACE_DTYPES = {
    "t": np.dtype("float64"),
    "direction": np.dtype("int8"),
    "length": np.dtype("int32"),
}
TRACE_DTYPE = np.dtype([(name, TRACE_DTYPES[name]) for name in TRACE_COLUMNS])


@dataclass(frozen=True, slots=True)
class PacketEvent:
    """One TCP segment with payload on the observed link.

    t: capture time in seconds (epoch while live; trace-relative once stored).
    direction: OUT (+1) or IN (-1).
    length: TCP payload bytes, always > 0 (zero-payload segments are dropped, ADR-005).
    """

    t: float
    direction: int
    length: int

    def __post_init__(self) -> None:
        if self.direction not in DIRECTIONS:
            raise ValueError(f"direction must be +1 or -1, got {self.direction!r}")
        if self.length <= 0:
            raise ValueError(f"length must be > 0, got {self.length!r}")


def to_trace(events: Iterable[PacketEvent]) -> np.ndarray:
    """Events -> trace array of TRACE_DTYPE, with `t` relative to the first event."""
    rows = [(e.t, e.direction, e.length) for e in events]
    if not rows:
        raise ValueError("a trace needs at least one packet")
    arr = np.array(rows, dtype=TRACE_DTYPE)
    arr["t"] -= arr["t"][0]
    return arr
