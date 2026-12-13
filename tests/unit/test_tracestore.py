"""Task 2.5: trace files round-trip exactly, invalid traces are refused, and the path builder only
produces <area>/<env>/<mode_tag>/<round_id>/<trace_id>.parquet."""

from pathlib import Path

import numpy as np
import pytest

from cipherpeek.common.schema import IN, OUT, TRACE_DTYPE, PacketEvent
from cipherpeek.common.tracestore import (
    TraceSchemaError,
    parse_rel_path,
    read_trace,
    trace_path,
    write_events,
    write_trace,
)


def sample() -> list[PacketEvent]:
    return [
        PacketEvent(1797139847.1 + i * 0.013, OUT if i % 3 == 0 else IN, 33 + i) for i in range(50)
    ]


def test_round_trip_is_exact_and_relative(tmp_path: Path) -> None:
    path = tmp_path / "a" / "b" / "x.parquet"
    written = write_events(path, sample())
    got = read_trace(path)
    assert got.dtype == TRACE_DTYPE
    np.testing.assert_array_equal(got, written)
    assert got["t"][0] == 0.0
    assert got["t"][-1] == pytest.approx(49 * 0.013)
    assert [p.name for p in path.parent.iterdir()] == ["x.parquet"]  # no temp files left behind


def make(t: list[float], d: list[int], n: list[int]) -> np.ndarray:
    arr = np.empty(len(t), dtype=TRACE_DTYPE)
    arr["t"], arr["direction"], arr["length"] = t, d, n
    return arr


@pytest.mark.parametrize(
    "bad",
    [
        make([0.5, 1.0], [1, -1], [10, 10]),  # not relative
        make([0.0, 1.0, 0.5], [1, -1, 1], [10, 10, 10]),  # time goes backwards
        make([0.0, float("nan")], [1, -1], [10, 10]),
        make([0.0, 1.0], [1, 0], [10, 10]),  # bad direction
        make([0.0, 1.0], [1, -1], [10, 0]),  # zero length
        np.empty(0, dtype=TRACE_DTYPE),
        np.zeros(3, dtype=[("t", "f8"), ("direction", "i8"), ("length", "i4")]),  # wrong dtype
    ],
)
def test_write_refuses_invalid_traces(tmp_path: Path, bad: np.ndarray) -> None:
    path = tmp_path / "x.parquet"
    with pytest.raises(TraceSchemaError):
        write_trace(path, bad)
    assert not path.exists()
    assert list(tmp_path.iterdir()) == []


def test_path_builder() -> None:
    p = trace_path("home-wifi", "m0", "r01", "t0001")
    assert str(p.rel_path) == "traces/home-wifi/m0/r01/t0001.parquet"
    q = trace_path("home-wifi", "m1-1a2b3c4d", "r05", "t9", area="quarantine")
    assert str(q.rel_path) == "quarantine/home-wifi/m1-1a2b3c4d/r05/t9.parquet"
    assert parse_rel_path(str(p.rel_path)) == p


@pytest.mark.parametrize(
    "rel",
    [
        "/abs/home/m0/r01/t1.parquet",
        "traces/home/m0/r01/../t1.parquet",
        "traces/home/m0/../../t1.parquet",
        "traces/home/m0/t1.parquet",  # too short
        "traces/home/m0/r01/x/t1.parquet",  # too long
        "traces/home/m0/r01/t1.csv",
        "other/home/m0/r01/t1.parquet",  # unknown area
        "traces/home wifi/m0/r01/t1.parquet",
        "traces/.hidden/m0/r01/t1.parquet",
        "traces/home/m0/r01/.parquet",
    ],
)
def test_parse_rel_path_rejects_unsafe_paths(rel: str) -> None:
    with pytest.raises(ValueError):
        parse_rel_path(rel)
