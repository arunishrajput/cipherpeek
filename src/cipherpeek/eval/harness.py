"""Shared pieces of the evaluation harness: provenance blocks (EXPERIMENTS §6), fold summaries,
datasets per variant, and repo-relative paths for result files."""

from pathlib import Path
from typing import Any

import numpy as np

from cipherpeek.common.paths import repo_root
from cipherpeek.common.provenance import git_sha, utc_now
from cipherpeek.eval.config import Variant
from cipherpeek.models.config import ModelsConfig
from cipherpeek.models.dataset import Dataset, Selector, load
from cipherpeek.models.train import library_versions

LIVE = "LIVE"


def provenance(experiment: str, d: Dataset, mcfg: ModelsConfig, label: str = LIVE) -> dict:
    return {
        "experiment": experiment,
        "label": label,
        "created_at": utc_now(),
        "git_sha": git_sha(),
        "data_selector": d.selector.as_dict(),
        "data_hash": d.data_hash,
        "n_traces": len(d),
        "versions": {
            "feature": d.feature_version,
            "segmenter": d.segmenter_version,
            **library_versions(),
        },
        "seeds": mcfg.seeds.model_dump(),
    }


def mean_std(rows: list[dict[str, float]]) -> dict[str, dict[str, float]]:
    """Mean and sample std (ddof=1) over folds of each metric."""
    keys = rows[0].keys()
    return {
        "mean": {k: float(np.mean([r[k] for r in rows])) for k in keys},
        "std": {k: float(np.std([r[k] for r in rows], ddof=1)) for k in keys},
    }


class Datasets:
    """One dataset per truncation, loaded once and shared by the variants."""

    def __init__(
        self, selector: Selector, mcfg: ModelsConfig, data: Path | None, cache: Path | None
    ):
        self.selector, self.mcfg, self.data, self.cache = selector, mcfg, data, cache
        self._by_n: dict[int | None, Dataset] = {}

    def get(self, variant: Variant) -> Dataset:
        n = self.mcfg.early_n if variant.early else None
        if n not in self._by_n:
            self._by_n[n] = load(self.selector, data=self.data, cache=self.cache, truncate_n=n)
        d = self._by_n[n]
        base = self._by_n.get(None)
        if base is not None and not np.array_equal(base.trace_ids, d.trace_ids):
            raise AssertionError("variants must see the same traces in the same order")
        return d


def rel(path: Path) -> str:
    """Repo-relative path for citing a result file (absolute if outside the repo)."""
    try:
        return str(path.resolve().relative_to(repo_root()))
    except ValueError:
        return str(path)


def variant_info(variant: Variant, d: Dataset, n_features: int) -> dict[str, Any]:
    return {
        "feature_groups": list(variant.groups()),
        "n_features": n_features,
        "truncate_n": d.truncate_n,
    }
