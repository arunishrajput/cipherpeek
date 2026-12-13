"""The shared tabular feature extractor (task 4.1): hand-computed values on a tiny trace,
determinism, group toggling, invariances, truncation, and a golden vector that pins
FEATURE_VERSION to the extractor's output."""

import json
import math
from pathlib import Path

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from cipherpeek.common.schema import TRACE_DTYPE
from cipherpeek.common.tracestore import TraceSchemaError
from cipherpeek.features import tabular as tab

GOLDEN = Path(__file__).parent / "data" / "features_golden.json"


def mk(rows: list[tuple[float, int, int]]) -> np.ndarray:
    return np.array(rows, dtype=TRACE_DTYPE)


TINY = mk([(0.0, 1, 100), (0.1, -1, 1448), (0.3, -1, 500), (0.6, 1, 50), (1.0, -1, 1000)])


def feats(trace: np.ndarray) -> dict[str, float]:
    return dict(zip(tab.FEATURE_NAMES, tab.extract(trace).tolist(), strict=True))


def random_trace(rng: np.random.Generator, n: int) -> np.ndarray:
    tr = np.empty(n, dtype=TRACE_DTYPE)
    tr["t"] = np.concatenate([[0.0], np.cumsum(rng.exponential(0.01, n - 1))])
    tr["direction"] = rng.choice([1, -1], size=n, p=[0.3, 0.7])
    tr["length"] = rng.integers(1, 1449, size=n)
    return tr


def test_names_are_unique_grouped_and_match_the_vector() -> None:
    assert len(set(tab.FEATURE_NAMES)) == len(tab.FEATURE_NAMES)
    assert len(tab.FEATURE_GROUPS) == len(tab.FEATURE_NAMES)
    assert all(
        n.split(".")[0] == g for n, g in zip(tab.FEATURE_NAMES, tab.FEATURE_GROUPS, strict=True)
    )
    assert set(tab.FEATURE_GROUPS) == set(tab.GROUPS)
    assert tab.extract(TINY).shape == (len(tab.FEATURE_NAMES),)
    assert tab.FEATURE_VERSION.startswith(f"{tab.FEATURE_ALGO}-")


def test_hand_computed_tiny_trace() -> None:
    f = feats(TINY)
    expect = {
        "counts.n_total": 5,
        "counts.n_out": 2,
        "counts.n_in": 3,
        "counts.frac_out": 0.4,
        "bytes.total": 3098,
        "bytes.out": 150,
        "bytes.in": 2948,
        "bytes.frac_out": 150 / 3098,
        "bytes.len_out_mean": 75,
        "bytes.len_out_std": 25,
        "bytes.len_out_p50": 75,
        "bytes.len_in_mean": 2948 / 3,
        "bytes.len_in_std": float(np.std([1448, 500, 1000])),
        "bytes.len_in_p50": 1000,
        "sizes.out_b0_100": 0.5,
        "sizes.out_b100_300": 0.5,
        "sizes.out_b1400_inf": 0.0,
        "sizes.in_b300_600": 1 / 3,
        "sizes.in_b1000_1400": 1 / 3,
        "sizes.in_b1400_inf": 1 / 3,
        "sizes.in_b0_100": 0.0,
        "bursts.n": 4,
        "bursts.out_pkts_mean": 1,
        "bursts.out_pkts_max": 1,
        "bursts.out_bytes_mean": 75,
        "bursts.in_pkts_mean": 1.5,
        "bursts.in_pkts_std": 0.5,
        "bursts.in_pkts_max": 2,
        "bursts.in_bytes_mean": 1474,
        "bursts.in_bytes_max": 1948,
        "bursts.in_n_ge10": 0,
        "timing.duration": 1.0,
        "timing.iat_mean": 0.25,
        "timing.iat_std": math.sqrt(0.0125),
        "timing.iat_p50": 0.25,
        "timing.iat_p90": 0.37,
        "timing.iat_max": 0.4,
        "timing.iat_out_mean": 0.6,
        "timing.iat_in_mean": 0.45,
        "timing.t_pkt25": 0.1,
        "timing.t_pkt50": 0.3,
        "timing.t_pkt75": 0.6,
        "timing.t_bytes_in50": 0.3,
        "timing.pkts_per_s": 5.0,
        "cumul.c01": 100,  # before the first packet's x: clamped
        "cumul.c04": 100,  # x = 0.2: the first packet
        "cumul.c06": -624,  # x = 0.3: halfway between 100 and -1348
        "cumul.c20": -2798,
        "early.len1": 100,
        "early.len2": -1448,
        "early.len5": -1000,
        "early.first20_n_out": 2,
        "early.first20_bytes_out": 150,
        "early.first20_bytes_in": 2948,
        "ordering.out_pos_mean": 0.375,
        "ordering.out_pos_std": 0.375,
        "ordering.conc_out_mean": 2,
        "ordering.conc_out_std": 0,
        "ordering.conc_out_max": 2,
        "ordering.last20_n_out": 2,
        "ordering.last20_bytes_in": 2948,
    }
    for name, want in expect.items():
        assert f[name] == pytest.approx(want), name


def test_single_packet_trace_is_finite() -> None:
    f = tab.extract(mk([(0.0, -1, 517)]))
    assert np.all(np.isfinite(f))
    d = feats(mk([(0.0, -1, 517)]))
    assert d["counts.n_out"] == 0 and d["timing.duration"] == 0 and d["timing.pkts_per_s"] == 0
    assert d["early.len1"] == -517 and d["early.len2"] == 0


def test_deterministic_and_pure() -> None:
    tr = random_trace(np.random.default_rng(1), 500)
    before = tr.copy()
    a, b = tab.extract(tr), tab.extract(tr)
    assert np.array_equal(a, b)
    assert np.array_equal(tr, before)  # input untouched


def test_group_toggling_selects_columns() -> None:
    tr = random_trace(np.random.default_rng(2), 300)
    full = tab.extract(tr)
    no_timing = [g for g in tab.GROUPS if g != "timing"]
    sub = tab.extract(tr, groups=no_timing)
    assert np.array_equal(sub, full[tab.columns(no_timing)])
    names = tab.feature_names(no_timing)
    assert len(names) == len(sub) and not any(n.startswith("timing.") for n in names)
    assert len(tab.columns()) == len(tab.FEATURE_NAMES)
    with pytest.raises(ValueError, match="unknown feature groups"):
        tab.extract(tr, groups=["timing", "nope"])


@settings(max_examples=50, deadline=None)
@given(seed=st.integers(0, 2**32 - 1), n=st.integers(1, 400), scale=st.floats(0.1, 10))
def test_scaling_time_changes_only_timing_features(seed: int, n: int, scale: float) -> None:
    tr = random_trace(np.random.default_rng(seed), n)
    scaled = tr.copy()
    scaled["t"] *= scale
    a, b = tab.extract(tr), tab.extract(scaled)
    non_timing = tab.columns([g for g in tab.GROUPS if g != "timing"])
    assert np.array_equal(a[non_timing], b[non_timing])
    for name, x, y in zip(tab.FEATURE_NAMES, a, b, strict=True):
        if not name.startswith("timing."):
            continue
        want = x / scale if name == "timing.pkts_per_s" else x * scale
        assert y == pytest.approx(want, rel=1e-9, abs=1e-12), name


@settings(max_examples=50, deadline=None)
@given(seed=st.integers(0, 2**32 - 1), n=st.integers(1, 400))
def test_counts_and_ordering_ignore_lengths(seed: int, n: int) -> None:
    rng = np.random.default_rng(seed)
    tr = random_trace(rng, n)
    other = tr.copy()
    other["length"] = rng.integers(1, 1449, size=n)
    a, b = tab.extract(tr), tab.extract(other)
    for name in tab.FEATURE_NAMES:
        if name.startswith("counts.") or name.split(".")[1] in (
            "out_pos_mean",
            "out_pos_std",
            "conc_out_mean",
            "conc_out_std",
            "conc_out_max",
            "last20_n_out",
            "first20_n_out",
        ):
            i = tab.FEATURE_NAMES.index(name)
            assert a[i] == b[i], name


def test_truncate() -> None:
    tr = random_trace(np.random.default_rng(3), 120)
    head = tab.truncate(tr, 50)
    assert len(head) == 50 and np.array_equal(head, tr[:50])
    first = int(tr["length"][0])
    head["length"][0] = first % 1448 + 1  # a copy: the original is untouched
    assert tr["length"][0] == first
    assert len(tab.truncate(tr, 500)) == 120
    with pytest.raises(ValueError):
        tab.truncate(tr, 0)


def test_truncate_then_extract_equals_extract_of_prefix() -> None:
    tr = random_trace(np.random.default_rng(4), 200)
    assert np.array_equal(tab.extract(tab.truncate(tr, 50)), tab.extract(tr[:50].copy()))


def test_rejects_invalid_traces() -> None:
    bad_t0 = TINY.copy()
    bad_t0["t"] += 1.0
    with pytest.raises(TraceSchemaError):
        tab.extract(bad_t0)
    with pytest.raises(TraceSchemaError):
        tab.extract(TINY[:0])


def golden_trace() -> np.ndarray:
    return random_trace(np.random.default_rng(20261213), 2000)


def test_golden_vector_pins_feature_version() -> None:
    """If this fails, the extractor's output changed. Bump FEATURE_ALGO (models trained on the old
    features become invalid), then regenerate the golden file:
    `uv run python tests/unit/test_features_tabular.py --regen`."""
    golden = json.loads(GOLDEN.read_text())
    assert golden["feature_version"] == tab.FEATURE_VERSION, (
        "FEATURE_VERSION changed: regenerate the golden file (see docstring)"
    )
    assert golden["names"] == list(tab.FEATURE_NAMES)
    np.testing.assert_allclose(tab.extract(golden_trace()), golden["values"], rtol=1e-9, atol=1e-9)


if __name__ == "__main__":
    import sys

    if "--regen" in sys.argv:
        GOLDEN.parent.mkdir(exist_ok=True)
        payload = {
            "feature_version": tab.FEATURE_VERSION,
            "names": list(tab.FEATURE_NAMES),
            "values": tab.extract(golden_trace()).tolist(),
        }
        GOLDEN.write_text(json.dumps(payload, indent=1) + "\n")
        print(f"wrote {GOLDEN} ({tab.FEATURE_VERSION})")
