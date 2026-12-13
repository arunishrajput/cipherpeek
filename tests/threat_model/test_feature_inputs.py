"""THREAT_MODEL §6: the feature extractors accept only the 3-column trace array (t, direction,
length) and nothing else: no extra fields (addresses, payload, hostnames), no other layouts.
Never weaken these tests to make a feature pass (CLAUDE.md rule 1)."""

import inspect

import numpy as np
import pandas as pd
import pytest

from cipherpeek.common.schema import TRACE_COLUMNS, TRACE_DTYPE, PacketEvent
from cipherpeek.common.tracestore import TraceSchemaError
from cipherpeek.features import sequence, tabular

pytestmark = pytest.mark.threat_model

EXTRACTORS = [tabular.extract, sequence.to_sequence, lambda tr: tabular.truncate(tr, 2)]


def good(n: int = 5) -> np.ndarray:
    tr = np.zeros(n, dtype=TRACE_DTYPE)
    tr["t"] = np.arange(n) * 0.01
    tr["direction"] = 1
    tr["length"] = 100
    return tr


def with_extra_field(name: str, dtype: str) -> np.ndarray:
    dt = np.dtype([*((c, TRACE_DTYPE[c]) for c in TRACE_COLUMNS), (name, dtype)])
    tr = np.zeros(5, dtype=dt)
    tr["t"] = np.arange(5) * 0.01
    tr["direction"] = 1
    tr["length"] = 100
    return tr


BAD_INPUTS = {
    "plain float matrix": np.column_stack([np.arange(5) * 0.01, np.ones(5), np.full(5, 100)]),
    "extra address field": with_extra_field("src_ip", "U15"),
    "extra payload field": with_extra_field("payload", "S64"),
    "extra hostname field": with_extra_field("host", "U64"),
    "reordered columns": np.zeros(
        5, dtype=[("length", "int32"), ("direction", "int8"), ("t", "float64")]
    ),
    "wrong column types": np.zeros(
        5, dtype=[("t", "float32"), ("direction", "int8"), ("length", "int32")]
    ),
    "list of tuples": [(0.0, 1, 100), (0.1, -1, 200)],
    "PacketEvents": [PacketEvent(0.0, 1, 100), PacketEvent(0.1, -1, 200)],
    "DataFrame": pd.DataFrame({"t": [0.0, 0.1], "direction": [1, -1], "length": [100, 200]}),
}


@pytest.mark.parametrize("fn", EXTRACTORS, ids=["extract", "to_sequence", "truncate"])
@pytest.mark.parametrize("name", list(BAD_INPUTS))
def test_extractors_refuse_anything_but_the_trace_array(fn, name: str) -> None:
    with pytest.raises(TraceSchemaError):
        fn(BAD_INPUTS[name])


@pytest.mark.parametrize("fn", EXTRACTORS, ids=["extract", "to_sequence", "truncate"])
def test_extractors_accept_the_trace_array(fn) -> None:
    fn(good())


def test_trace_dtype_is_exactly_the_three_observer_fields() -> None:
    assert TRACE_DTYPE.names == ("t", "direction", "length")


def test_extractor_signatures_take_only_the_trace() -> None:
    for fn, allowed in [
        (tabular.extract, ["trace", "groups"]),
        (tabular.truncate, ["trace", "n"]),
        (sequence.to_sequence, ["trace"]),
    ]:
        params = inspect.signature(fn).parameters
        assert list(params) == allowed, fn.__name__
        assert params["trace"].annotation is np.ndarray
