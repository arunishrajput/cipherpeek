"""The attacker algorithms (RF, XGBoost) and the seeded configuration sampler (EXPERIMENTS §5)."""

import itertools
from typing import Any

import numpy as np
from sklearn.ensemble import RandomForestClassifier
from xgboost import XGBClassifier

from cipherpeek.models.config import Algo, AlgoConfig

# How feature importance is measured per algorithm (reported with every importance figure).
IMPORTANCE_KIND = {"rf": "mean decrease in impurity", "xgb": "gain"}


def sample_configs(space: dict[str, list[Any]], n_iter: int, seed: int) -> list[dict[str, Any]]:
    """`n_iter` distinct configurations drawn without replacement from the grid of `space`
    (all of them if the grid is smaller), in the order drawn."""
    keys = list(space)
    grid = list(itertools.product(*(space[k] for k in keys)))
    picks = np.random.default_rng(seed).choice(
        len(grid), size=min(n_iter, len(grid)), replace=False
    )
    return [dict(zip(keys, grid[i], strict=True)) for i in picks]


def make_estimator(algo: Algo, cfg: AlgoConfig, params: dict[str, Any], seed: int) -> Any:
    if algo == "rf":
        return RandomForestClassifier(**cfg.fixed, **params, random_state=seed)
    if algo == "xgb":
        return XGBClassifier(**cfg.fixed, **params, random_state=seed, importance_type="gain")
    raise ValueError(f"unknown algo {algo!r}")


def importances(model: Any) -> np.ndarray:
    """Normalised importances (sum 1, or all zeros if the model found none)."""
    imp = np.asarray(model.feature_importances_, dtype=np.float64)
    total = imp.sum()
    return imp / total if total > 0 else imp
