"""Tabular features of one trace: the shared extractor for training and live inference
(ARCHITECTURE §12, CLAUDE.md rule 3).

`extract(trace)` is a pure function of the 3-column trace array (t, direction, length) and nothing
else: it refuses any other input (`tests/threat_model/test_feature_inputs.py`). The features are in
the spirit of k-FP and CUMUL, in groups:

| group     | what it describes                                                        |
|-----------|--------------------------------------------------------------------------|
| counts    | packets per direction                                                    |
| bytes     | payload bytes per direction, packet-size mean / std / median             |
| sizes     | packet-size histogram per direction (fractions)                          |
| bursts    | runs of consecutive same-direction packets: number, packets, bytes       |
| timing    | duration, inter-arrival times, when the load reaches 25/50/75 % of it    |
| cumul     | cumulative signed bytes sampled at evenly spaced points of the sequence  |
| early     | signed sizes of the first packets, direction/bytes of the first window   |
| ordering  | where the outgoing packets sit, their concentration per chunk, last window |

Only the `timing` group reads `t`; every other group depends on the order of packets, their
directions and lengths only. Switching `timing` off (the ablation in Exp 1) therefore removes all
dependence on network timing.

Versioning: the constants below define the feature set. `FEATURE_VERSION` is `FEATURE_ALGO` plus a
hash of the constants and names, so changing a constant changes the version by itself. Changing
the code's logic must bump `FEATURE_ALGO`; the golden test (`tests/unit/test_features_tabular.py`)
fails on any change in output, as a reminder. A new version invalidates dependent models (the
registry refuses them) and the feature cache.
"""

import hashlib
import json
import math
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass

import numpy as np

from cipherpeek.common.schema import OUT
from cipherpeek.common.tracestore import validate_trace

FEATURE_ALGO = 1

# Feature-set constants (part of FEATURE_VERSION).
SIZE_EDGES = (100, 300, 600, 1000, 1400)  # payload-byte bin edges; bins are [lo, hi)
CUMUL_POINTS = 20  # samples of the cumulative signed-bytes curve
FIRST_LENGTHS = 5  # signed sizes of the first packets
EARLY_WINDOW = 20  # packets in the "first packets" window
LAST_WINDOW = 20  # packets in the "last packets" window
CHUNK = 20  # packets per chunk for the outgoing-concentration features
BIG_BURST = 10  # an incoming burst with at least this many packets counts as big
PKT_TIME_QUANTILES = (25, 50, 75)  # % of packets seen -> time
IAT_PERCENTILES = (50, 90)


@dataclass(frozen=True, slots=True)
class _Ctx:
    """Arrays every group needs, computed once per trace."""

    t: np.ndarray
    d: np.ndarray
    length: np.ndarray  # float64
    out: np.ndarray  # bool mask
    n: int


def _mean(a: np.ndarray) -> float:
    return float(a.mean()) if a.size else 0.0


def _std(a: np.ndarray) -> float:
    return float(a.std()) if a.size else 0.0


def _max(a: np.ndarray) -> float:
    return float(a.max()) if a.size else 0.0


def _pct(a: np.ndarray, q: float) -> float:
    return float(np.percentile(a, q)) if a.size else 0.0


def _ratio(a: float, b: float) -> float:
    return a / b if b else 0.0


# --- groups --------------------------------------------------------------------------------------


def _counts(c: _Ctx) -> list[float]:
    n_out = float(c.out.sum())
    return [c.n, n_out, c.n - n_out, n_out / c.n]


def _bytes(c: _Ctx) -> list[float]:
    lo, li = c.length[c.out], c.length[~c.out]
    b_out, b_in = float(lo.sum()), float(li.sum())
    total = b_out + b_in
    return [
        total,
        b_out,
        b_in,
        b_out / total,
        _mean(lo),
        _std(lo),
        _pct(lo, 50),
        _mean(li),
        _std(li),
        _pct(li, 50),
    ]


def _size_bin_names() -> list[str]:
    edges = (0, *SIZE_EDGES, None)
    return [
        f"b{lo}_{hi if hi is not None else 'inf'}" for lo, hi in zip(edges, edges[1:], strict=False)
    ]


def _sizes(c: _Ctx) -> list[float]:
    vals: list[float] = []
    nbins = len(SIZE_EDGES) + 1
    for mask in (c.out, ~c.out):
        lengths = c.length[mask]
        counts = np.bincount(np.searchsorted(SIZE_EDGES, lengths, side="right"), minlength=nbins)
        vals.extend((counts / lengths.size if lengths.size else counts * 0.0).tolist())
    return vals


def _bursts(c: _Ctx) -> list[float]:
    starts = np.flatnonzero(np.r_[True, c.d[1:] != c.d[:-1]])
    pkts = np.diff(np.r_[starts, c.n]).astype(np.float64)
    nbytes = np.add.reduceat(c.length, starts)
    is_out = c.d[starts] == OUT
    po, pi, bo, bi = pkts[is_out], pkts[~is_out], nbytes[is_out], nbytes[~is_out]
    return [
        float(starts.size),
        _mean(po),
        _max(po),
        _mean(bo),
        _mean(pi),
        _std(pi),
        _max(pi),
        _mean(bi),
        _max(bi),
        float((pi >= BIG_BURST).sum()),
    ]


def _timing(c: _Ctx) -> list[float]:
    t = c.t
    duration = float(t[-1])
    iat = np.diff(t)
    vals = [duration, _mean(iat), _std(iat), *(_pct(iat, q) for q in IAT_PERCENTILES), _max(iat)]
    vals += [_mean(np.diff(t[c.out])), _mean(np.diff(t[~c.out]))]
    vals += [float(t[max(math.ceil(q / 100 * c.n) - 1, 0)]) for q in PKT_TIME_QUANTILES]
    cum_in = np.cumsum(np.where(c.out, 0.0, c.length))
    half = cum_in[-1] / 2
    vals.append(float(t[np.searchsorted(cum_in, half, side="left")]) if half > 0 else 0.0)
    vals.append(_ratio(c.n, duration))
    return vals


def _cumul(c: _Ctx) -> list[float]:
    cum = np.cumsum(c.d * c.length)
    x = np.arange(1, c.n + 1) / c.n
    xs = np.arange(1, CUMUL_POINTS + 1) / CUMUL_POINTS
    return np.interp(xs, x, cum).tolist()


def _early(c: _Ctx) -> list[float]:
    first = np.zeros(FIRST_LENGTHS)
    k = min(FIRST_LENGTHS, c.n)
    first[:k] = (c.d * c.length)[:k]
    w_out, w_len = c.out[:EARLY_WINDOW], c.length[:EARLY_WINDOW]
    window = [float(w_out.sum()), float(w_len[w_out].sum()), float(w_len[~w_out].sum())]
    return [*first.tolist(), *window]


def _ordering(c: _Ctx) -> list[float]:
    pos = np.flatnonzero(c.out) / (c.n - 1) if c.n > 1 else np.zeros(int(c.out.sum()))
    conc = np.add.reduceat(c.out.astype(np.float64), np.arange(0, c.n, CHUNK))
    l_out, l_len = c.out[-LAST_WINDOW:], c.length[-LAST_WINDOW:]
    return [
        _mean(pos),
        _std(pos),
        _mean(conc),
        _std(conc),
        _max(conc),
        float(l_out.sum()),
        float(l_len[~l_out].sum()),
    ]


_DIRS = ("out", "in")
_GROUPS: tuple[tuple[str, tuple[str, ...], Callable[[_Ctx], list[float]]], ...] = (
    ("counts", ("n_total", "n_out", "n_in", "frac_out"), _counts),
    (
        "bytes",
        (
            "total",
            "out",
            "in",
            "frac_out",
            *(f"len_{d}_{s}" for d in _DIRS for s in ("mean", "std", "p50")),
        ),
        _bytes,
    ),
    ("sizes", tuple(f"{d}_{b}" for d in _DIRS for b in _size_bin_names()), _sizes),
    (
        "bursts",
        (
            "n",
            "out_pkts_mean",
            "out_pkts_max",
            "out_bytes_mean",
            "in_pkts_mean",
            "in_pkts_std",
            "in_pkts_max",
            "in_bytes_mean",
            "in_bytes_max",
            f"in_n_ge{BIG_BURST}",
        ),
        _bursts,
    ),
    (
        "timing",
        (
            "duration",
            "iat_mean",
            "iat_std",
            *(f"iat_p{q}" for q in IAT_PERCENTILES),
            "iat_max",
            "iat_out_mean",
            "iat_in_mean",
            *(f"t_pkt{q}" for q in PKT_TIME_QUANTILES),
            "t_bytes_in50",
            "pkts_per_s",
        ),
        _timing,
    ),
    ("cumul", tuple(f"c{k:02d}" for k in range(1, CUMUL_POINTS + 1)), _cumul),
    (
        "early",
        (
            *(f"len{k}" for k in range(1, FIRST_LENGTHS + 1)),
            f"first{EARLY_WINDOW}_n_out",
            f"first{EARLY_WINDOW}_bytes_out",
            f"first{EARLY_WINDOW}_bytes_in",
        ),
        _early,
    ),
    (
        "ordering",
        (
            "out_pos_mean",
            "out_pos_std",
            "conc_out_mean",
            "conc_out_std",
            "conc_out_max",
            f"last{LAST_WINDOW}_n_out",
            f"last{LAST_WINDOW}_bytes_in",
        ),
        _ordering,
    ),
)

GROUPS: tuple[str, ...] = tuple(g for g, _, _ in _GROUPS)
FEATURE_NAMES: tuple[str, ...] = tuple(f"{g}.{n}" for g, names, _ in _GROUPS for n in names)
FEATURE_GROUPS: tuple[str, ...] = tuple(g for g, names, _ in _GROUPS for _ in names)

_PARAMS = {
    "size_edges": SIZE_EDGES,
    "cumul_points": CUMUL_POINTS,
    "first_lengths": FIRST_LENGTHS,
    "early_window": EARLY_WINDOW,
    "last_window": LAST_WINDOW,
    "chunk": CHUNK,
    "big_burst": BIG_BURST,
    "pkt_time_quantiles": PKT_TIME_QUANTILES,
    "iat_percentiles": IAT_PERCENTILES,
}
_DIGEST = hashlib.sha256(
    json.dumps({"params": _PARAMS, "names": FEATURE_NAMES}, sort_keys=True).encode()
).hexdigest()
FEATURE_VERSION = f"{FEATURE_ALGO}-{_DIGEST[:8]}"


# --- public API ----------------------------------------------------------------------------------


def check_groups(groups: Iterable[str]) -> tuple[str, ...]:
    """Validate group names; returns them in canonical order."""
    wanted = set(groups)
    unknown = wanted - set(GROUPS)
    if unknown:
        raise ValueError(f"unknown feature groups {sorted(unknown)}; known: {GROUPS}")
    return tuple(g for g in GROUPS if g in wanted)


def columns(groups: Collection[str] | None = None) -> np.ndarray:
    """Indices into FEATURE_NAMES of the features in `groups` (all groups if None)."""
    keep = set(check_groups(groups)) if groups is not None else set(GROUPS)
    return np.array([i for i, g in enumerate(FEATURE_GROUPS) if g in keep], dtype=np.intp)


def feature_names(groups: Collection[str] | None = None) -> tuple[str, ...]:
    return tuple(FEATURE_NAMES[i] for i in columns(groups))


def truncate(trace: np.ndarray, n: int) -> np.ndarray:
    """The first `n` packets (a copy). Used for the early-prefix model, in training and live."""
    validate_trace(trace)
    if n < 1:
        raise ValueError(f"n must be >= 1, got {n}")
    return trace[:n].copy()


def extract(trace: np.ndarray, groups: Collection[str] | None = None) -> np.ndarray:
    """Feature vector (float64) of one trace, in FEATURE_NAMES order (restricted to `groups`).

    `trace` must be a TRACE_DTYPE array (exactly t, direction, length), trace-relative;
    anything else raises `TraceSchemaError`.
    """
    validate_trace(trace)
    ctx = _Ctx(
        t=trace["t"],
        d=trace["direction"].astype(np.float64),
        length=trace["length"].astype(np.float64),
        out=trace["direction"] == OUT,
        n=len(trace),
    )
    vals: list[float] = []
    for group, names, fn in _GROUPS:
        part = fn(ctx)
        if len(part) != len(names):
            raise AssertionError(f"group {group}: {len(part)} values for {len(names)} names")
        vals.extend(part)
    x = np.asarray(vals, dtype=np.float64)
    return x if groups is None else x[columns(groups)]


def extract_many(traces: Iterable[np.ndarray]) -> np.ndarray:
    """Stack `extract` over traces: shape (n_traces, len(FEATURE_NAMES))."""
    rows = [extract(tr) for tr in traces]
    if not rows:
        return np.empty((0, len(FEATURE_NAMES)))
    return np.vstack(rows)
