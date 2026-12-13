"""Sequence representation (task 4.2): shape, padding, truncation, channel values."""

import numpy as np
import pytest

from cipherpeek.common.schema import TRACE_DTYPE
from cipherpeek.common.tracestore import TraceSchemaError
from cipherpeek.features import sequence as seq


def mk(n: int) -> np.ndarray:
    tr = np.empty(n, dtype=TRACE_DTYPE)
    tr["t"] = np.arange(n) * 0.001
    tr["direction"] = np.where(np.arange(n) % 3 == 0, 1, -1)
    tr["length"] = 1500 - (np.arange(n) % 1000)
    return tr


def test_short_trace_is_zero_padded() -> None:
    tr = mk(3)
    s = seq.to_sequence(tr)
    assert s.shape == (2, seq.SEQ_LEN) and s.dtype == np.float32
    assert s[0, :3].tolist() == [1, -1, -1]
    assert s[1, :3].tolist() == pytest.approx([1.0, -1499 / 1500, -1498 / 1500])
    assert not s[:, 3:].any()


def test_long_trace_is_truncated() -> None:
    tr = mk(seq.SEQ_LEN + 123)
    s = seq.to_sequence(tr)
    assert s.shape == (2, seq.SEQ_LEN)
    assert np.array_equal(s[0], tr["direction"][: seq.SEQ_LEN].astype(np.float32))


def test_ignores_time() -> None:
    tr = mk(50)
    other = tr.copy()
    other["t"] *= 7
    assert np.array_equal(seq.to_sequence(tr), seq.to_sequence(other))


def test_rejects_non_traces() -> None:
    with pytest.raises(TraceSchemaError):
        seq.to_sequence(np.zeros((10, 3)))
    assert seq.SEQUENCE_VERSION.startswith(f"{seq.SEQUENCE_ALGO}-")
