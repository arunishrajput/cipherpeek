"""THREAT_MODEL §6: PacketEvent carries exactly (t, direction, length), and a stored trace has
exactly those three columns. Never weaken these tests to make a feature pass (CLAUDE.md rule 1)."""

import dataclasses
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from cipherpeek.common.schema import (
    IN,
    OUT,
    TRACE_COLUMNS,
    TRACE_DTYPE,
    PacketEvent,
    to_trace,
)
from cipherpeek.common.tracestore import TraceSchemaError, read_trace, write_events, write_trace

ALLOWED = ("t", "direction", "length")


def test_packet_event_has_exactly_the_three_fields() -> None:
    assert tuple(f.name for f in dataclasses.fields(PacketEvent)) == ALLOWED
    assert PacketEvent.__slots__ == ALLOWED  # no hidden attributes can be attached


def test_packet_event_is_frozen_and_slotted() -> None:
    e = PacketEvent(1.0, OUT, 100)
    with pytest.raises(dataclasses.FrozenInstanceError):
        e.length = 5  # type: ignore[misc]
    with pytest.raises((AttributeError, TypeError)):
        e.src = "10.0.0.1"  # type: ignore[attr-defined]


@pytest.mark.parametrize("direction", [0, 2, -2])
def test_packet_event_rejects_bad_direction(direction: int) -> None:
    with pytest.raises(ValueError):
        PacketEvent(0.0, direction, 10)


@pytest.mark.parametrize("length", [0, -1])
def test_packet_event_rejects_non_positive_length(length: int) -> None:
    with pytest.raises(ValueError):
        PacketEvent(0.0, IN, length)


def test_trace_columns_and_dtypes() -> None:
    assert TRACE_COLUMNS == ALLOWED
    assert TRACE_DTYPE.names == ALLOWED
    assert [TRACE_DTYPE[n] for n in ALLOWED] == [
        np.dtype("float64"),
        np.dtype("int8"),
        np.dtype("int32"),
    ]


def test_to_trace_is_relative_and_three_columns() -> None:
    arr = to_trace([PacketEvent(100.5, OUT, 10), PacketEvent(101.0, IN, 1448)])
    assert arr.dtype == TRACE_DTYPE
    assert arr["t"].tolist() == [0.0, 0.5]
    assert arr["direction"].tolist() == [1, -1]
    assert arr["length"].tolist() == [10, 1448]


def test_to_trace_rejects_empty() -> None:
    with pytest.raises(ValueError):
        to_trace([])


# --- stored traces (cipherpeek.common.tracestore is the only reader/writer) -----------------------


def _events() -> list[PacketEvent]:
    return [PacketEvent(10.0 + i * 0.01, OUT if i % 2 else IN, 100 + i) for i in range(20)]


def test_stored_trace_has_exactly_three_columns(tmp_path: Path) -> None:
    path = tmp_path / "t.parquet"
    write_events(path, _events())
    schema = pq.read_schema(path)
    assert tuple(schema.names) == ALLOWED
    assert [str(f.type) for f in schema] == ["double", "int8", "int32"]


def test_write_rejects_extra_columns(tmp_path: Path) -> None:
    extra = np.zeros(3, dtype=[*TRACE_DTYPE.descr, ("src", "U16")])
    with pytest.raises(TraceSchemaError):
        write_trace(tmp_path / "t.parquet", extra)  # type: ignore[arg-type]
    assert not (tmp_path / "t.parquet").exists()


def _write_raw(path: Path, columns: dict[str, pa.Array]) -> None:
    pq.write_table(pa.table(columns), path)


def _ok_columns() -> dict[str, pa.Array]:
    return {
        "t": pa.array([0.0, 0.5], pa.float64()),
        "direction": pa.array([1, -1], pa.int8()),
        "length": pa.array([10, 20], pa.int32()),
    }


@pytest.mark.parametrize(
    "mutate",
    [
        lambda c: {**c, "hostname": pa.array(["a.example", "b.example"])},  # extra column
        lambda c: {k: v for k, v in c.items() if k != "length"},  # missing column
        lambda c: {"direction": c["direction"], "t": c["t"], "length": c["length"]},  # reordered
        lambda c: {**c, "length": pa.array([10, 20], pa.int64())},  # wrong type
        lambda c: {**c, "length": pa.array([10, None], pa.int32())},  # null
    ],
)
def test_read_rejects_anything_but_the_three_columns(tmp_path: Path, mutate) -> None:
    path = tmp_path / "t.parquet"
    _write_raw(path, _ok_columns())
    assert read_trace(path).dtype == TRACE_DTYPE  # the control file is accepted
    _write_raw(path, mutate(_ok_columns()))
    with pytest.raises(TraceSchemaError):
        read_trace(path)
