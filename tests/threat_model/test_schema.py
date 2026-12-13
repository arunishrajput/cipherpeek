"""THREAT_MODEL §6: PacketEvent carries exactly (t, direction, length), and a stored trace has
exactly those three columns. Never weaken these tests to make a feature pass (CLAUDE.md rule 1)."""

import dataclasses

import numpy as np
import pytest

from cipherpeek.common.schema import (
    IN,
    OUT,
    TRACE_COLUMNS,
    TRACE_DTYPE,
    PacketEvent,
    to_trace,
)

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
