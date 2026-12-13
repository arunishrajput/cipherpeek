"""The only reader and writer of trace files (ARCHITECTURE §8, THREAT_MODEL §5.4).

A trace file is Parquet with exactly the columns t (float64), direction (int8), length (int32), in
that order, with `t` in seconds since the trace's first packet. Both `write_trace` and `read_trace`
refuse anything else: extra or missing columns, other types, nulls, or out-of-range values.

Paths: `<area>/<env>/<mode_tag>/<round_id>/<trace_id>.parquet` under the data dir, with area
`traces` or `quarantine` (DATASET.md §7). Path components are opaque ids; they never contain site
names (THREAT_MODEL §5.6).
"""

import os
import re
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from cipherpeek.common.schema import (
    DIRECTIONS,
    TRACE_COLUMNS,
    TRACE_DTYPE,
    PacketEvent,
    to_trace,
)

TRACE_SUFFIX = ".parquet"
AREAS = ("traces", "quarantine")
ARROW_SCHEMA = pa.schema(
    [
        pa.field("t", pa.float64(), nullable=False),
        pa.field("direction", pa.int8(), nullable=False),
        pa.field("length", pa.int32(), nullable=False),
    ]
)
assert tuple(ARROW_SCHEMA.names) == TRACE_COLUMNS
_COMPONENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class TraceSchemaError(ValueError):
    pass


def validate_trace(trace: np.ndarray) -> None:
    """Raise TraceSchemaError unless `trace` is a valid, trace-relative TRACE_DTYPE array."""
    if not isinstance(trace, np.ndarray) or trace.dtype != TRACE_DTYPE:
        got = getattr(trace, "dtype", type(trace).__name__)
        raise TraceSchemaError(f"trace must have dtype {TRACE_DTYPE}, got {got}")
    if trace.ndim != 1 or len(trace) == 0:
        raise TraceSchemaError("trace must be a non-empty 1-D array")
    t = trace["t"]
    if not np.all(np.isfinite(t)):
        raise TraceSchemaError("t must be finite")
    if t[0] != 0.0:
        raise TraceSchemaError("t must be relative to the first packet (t[0] == 0)")
    if np.any(np.diff(t) < 0):
        raise TraceSchemaError("t must be non-decreasing")
    if not np.all(np.isin(trace["direction"], DIRECTIONS)):
        raise TraceSchemaError("direction must be +1 or -1")
    if np.any(trace["length"] <= 0):
        raise TraceSchemaError("length must be > 0")


def write_trace(path: Path, trace: np.ndarray) -> None:
    """Validate and write atomically (temp file in the same dir, then rename)."""
    validate_trace(trace)
    table = pa.Table.from_arrays(
        [pa.array(trace[name]) for name in TRACE_COLUMNS], schema=ARROW_SCHEMA
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=TRACE_SUFFIX)
    os.close(fd)
    try:
        pq.write_table(table, tmp, compression="zstd")
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def write_events(path: Path, events: Iterable[PacketEvent]) -> np.ndarray:
    trace = to_trace(events)
    write_trace(path, trace)
    return trace


def read_trace(path: Path) -> np.ndarray:
    """Read and validate a trace file; returns a TRACE_DTYPE array."""
    table = pq.read_table(path)
    if tuple(table.schema.names) != TRACE_COLUMNS:
        raise TraceSchemaError(
            f"{path}: columns must be exactly {TRACE_COLUMNS}, got {table.schema.names}"
        )
    for field, want in zip(table.schema, ARROW_SCHEMA, strict=True):
        if field.type != want.type:
            raise TraceSchemaError(
                f"{path}: column {field.name} must be {want.type}, got {field.type}"
            )
        if table.column(field.name).null_count:
            raise TraceSchemaError(f"{path}: column {field.name} has nulls")
    trace = np.empty(table.num_rows, dtype=TRACE_DTYPE)
    for name in TRACE_COLUMNS:
        trace[name] = table.column(name).to_numpy()
    validate_trace(trace)
    return trace


# --- paths ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class TracePath:
    area: str
    env: str
    mode_tag: str
    round_id: str
    trace_id: str

    @property
    def rel_path(self) -> PurePosixPath:
        return PurePosixPath(
            self.area, self.env, self.mode_tag, self.round_id, self.trace_id + TRACE_SUFFIX
        )


def trace_path(
    env: str, mode_tag: str, round_id: str, trace_id: str, area: str = "traces"
) -> TracePath:
    if area not in AREAS:
        raise ValueError(f"area must be one of {AREAS}, got {area!r}")
    for name, value in [("env", env), ("mode_tag", mode_tag), ("round_id", round_id)]:
        _check_component(name, value)
    _check_component("trace_id", trace_id)
    return TracePath(area, env, mode_tag, round_id, trace_id)


def parse_rel_path(rel_path: str) -> TracePath:
    """Validate a data-dir-relative trace path (e.g. from the recording API) and split it."""
    p = PurePosixPath(rel_path)
    if p.is_absolute() or len(p.parts) != 5 or p.suffix != TRACE_SUFFIX:
        raise ValueError(
            "rel_path must be <area>/<env>/<mode_tag>/<round_id>/<trace_id>.parquet, "
            f"got {rel_path!r}"
        )
    area, env, mode_tag, round_id, filename = p.parts
    return trace_path(env, mode_tag, round_id, filename[: -len(TRACE_SUFFIX)], area)


def _check_component(name: str, value: str) -> None:
    if not _COMPONENT.fullmatch(value):
        raise ValueError(f"{name} must match {_COMPONENT.pattern}, got {value!r}")
