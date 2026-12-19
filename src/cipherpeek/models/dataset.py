"""Datasets for training and evaluation (task 4.3): index selection -> feature matrix + labels.

`load(selector)` picks the OK index lines of one env + mode tag + kinds (DATASET §7), reads their
trace files through `tracestore` (3 columns only), and extracts features with the shared
extractor, optionally on `truncate(trace, n)` (the early-prefix model).

Network calibration (P11, ADR-019) trains on several environments at once: `env="home-wifi+office"`.
Their rounds are then qualified by env (`office/r01`), so rounds of different networks are
different CV groups. A single env behaves exactly as before (same rows, ids and hashes).

Features are cached under `artifacts/features/<FEATURE_VERSION>/<data_hash>[-n<k>].parquet`. The
cache holds trace ids + feature columns only (no labels); a cache whose trace ids don't match the
selection is rebuilt. Labels and rounds always come from the index.
"""

import os
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from cipherpeek.common import index
from cipherpeek.common.index import IndexRecord
from cipherpeek.common.paths import artifacts_dir, data_dir
from cipherpeek.common.tracestore import read_trace
from cipherpeek.features import tabular

UNMONITORED = "unmonitored"  # the open-world background class (EXPERIMENTS §2.3)
KINDS = ("monitored", "unmonitored")
ENV_SEP = "+"  # Selector.env "a+b": the traces of several environments (network calibration)


@dataclass(frozen=True)
class Selector:
    env: str
    mode_tag: str
    kinds: tuple[str, ...]

    def __post_init__(self) -> None:
        bad = set(self.kinds) - set(KINDS)
        if bad or not self.kinds:
            raise ValueError(f"kinds must be a non-empty subset of {KINDS}, got {self.kinds}")

    @property
    def envs(self) -> tuple[str, ...]:
        return tuple(self.env.split(ENV_SEP))

    def as_dict(self) -> dict[str, object]:
        """The provenance `data_selector` (EXPERIMENTS §6)."""
        return {
            "env": self.env,
            "mode_tag": self.mode_tag,
            "kind": list(self.kinds),
            "status": "ok",
        }


@dataclass(frozen=True)
class Dataset:
    selector: Selector
    X: np.ndarray  # (n, len(FEATURE_NAMES)) float64, all feature groups
    site_ids: np.ndarray  # (n,) str: the collector's label
    kinds: np.ndarray  # (n,) str: monitored | unmonitored
    rounds: np.ndarray  # (n,) str: round_id, the CV group
    trace_ids: np.ndarray  # (n,) str
    data_hash: str
    segmenter_version: str
    feature_version: str
    truncate_n: int | None

    def __len__(self) -> int:
        return len(self.trace_ids)

    def labels(self, open_world: bool) -> np.ndarray:
        """Class labels: the site id, or UNMONITORED for every unmonitored trace (open world)."""
        if not open_world:
            if np.any(self.kinds != "monitored"):
                raise ValueError("closed-world labels need a monitored-only dataset")
            return self.site_ids.copy()
        return np.where(self.kinds == "monitored", self.site_ids, UNMONITORED)

    def provenance(self) -> dict[str, object]:
        return {
            "data_selector": self.selector.as_dict(),
            "data_hash": self.data_hash,
            "n_traces": len(self),
            "truncate_n": self.truncate_n,
        }


def select_records(data: Path, selector: Selector) -> list[IndexRecord]:
    """OK index lines of the selection, in a fixed order (round, kind, site, slot, trace id)."""
    envs = selector.envs
    recs = [
        r
        for r in index.select(
            index.read(index.index_path(data)), mode_tag=selector.mode_tag, status="ok"
        )
        if r.env in envs and r.kind in selector.kinds
    ]
    if not recs:
        raise ValueError(f"no OK traces for {selector.as_dict()} in {data}")
    if any(r.site_id == UNMONITORED for r in recs):
        raise ValueError(f"site id {UNMONITORED!r} is reserved for the open-world class")
    return sorted(recs, key=lambda r: (round_of(r, envs), r.kind, r.site_id, r.slot, r.trace_id))


def round_of(r: IndexRecord, envs: tuple[str, ...]) -> str:
    """The CV group of a trace: its round, qualified by env when several envs are selected."""
    return r.round_id if len(envs) == 1 else f"{r.env}/{r.round_id}"


def _cache_path(cache: Path, data_hash: str, truncate_n: int | None) -> Path:
    suffix = f"-n{truncate_n}" if truncate_n is not None else ""
    return cache / tabular.FEATURE_VERSION / f"{data_hash}{suffix}.parquet"


def _read_cache(path: Path, trace_ids: list[str]) -> np.ndarray | None:
    if not path.exists():
        return None
    table = pq.read_table(path)
    if table.schema.names != ["trace_id", *tabular.FEATURE_NAMES]:
        return None
    if table.column("trace_id").to_pylist() != trace_ids:
        return None
    return np.column_stack(
        [table.column(n).to_numpy().astype(np.float64) for n in tabular.FEATURE_NAMES]
    )


def _write_cache(path: Path, trace_ids: list[str], X: np.ndarray) -> None:
    cols = {"trace_id": pa.array(trace_ids, pa.string())}
    cols.update({n: pa.array(X[:, i], pa.float64()) for i, n in enumerate(tabular.FEATURE_NAMES)})
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".parquet")
    os.close(fd)
    try:
        pq.write_table(pa.table(cols), tmp, compression="zstd")
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _extract(data: Path, recs: list[IndexRecord], truncate_n: int | None) -> np.ndarray:
    rows = []
    for r in recs:
        trace = read_trace(index.trace_file(data, r))
        if len(trace) != r.n_packets:
            raise ValueError(f"trace {r.trace_id}: {len(trace)} rows, index says {r.n_packets}")
        if truncate_n is not None:
            trace = tabular.truncate(trace, truncate_n)
        rows.append(tabular.extract(trace))
    return np.vstack(rows)


def load(
    selector: Selector,
    data: Path | None = None,
    cache: Path | None = None,
    truncate_n: int | None = None,
    use_cache: bool = True,
) -> Dataset:
    data = data or data_dir()
    cache = cache or artifacts_dir() / "features"
    recs = select_records(data, selector)
    seg = {r.segmenter_version for r in recs}
    if len(seg) != 1 or None in seg:
        raise ValueError(f"selection mixes segmenter versions {sorted(map(str, seg))}")
    dhash = index.data_hash(data, recs)
    trace_ids = [r.trace_id for r in recs]
    path = _cache_path(cache, dhash, truncate_n)
    X = _read_cache(path, trace_ids) if use_cache else None
    if X is None:
        X = _extract(data, recs, truncate_n)
        if use_cache:
            _write_cache(path, trace_ids, X)
    return Dataset(
        selector=selector,
        X=X,
        site_ids=np.array([r.site_id for r in recs]),
        kinds=np.array([r.kind for r in recs]),
        rounds=np.array([round_of(r, selector.envs) for r in recs]),
        trace_ids=np.array(trace_ids),
        data_hash=dhash,
        segmenter_version=str(seg.pop()),
        feature_version=tabular.FEATURE_VERSION,
        truncate_n=truncate_n,
    )


def subset(d: Dataset, rows: np.ndarray) -> Dataset:
    """The rows of `d` (an evaluation split; its data_hash still names the whole selection)."""
    return replace(
        d,
        X=d.X[rows],
        site_ids=d.site_ids[rows],
        kinds=d.kinds[rows],
        rounds=d.rounds[rows],
        trace_ids=d.trace_ids[rows],
    )
