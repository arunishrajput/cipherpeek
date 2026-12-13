"""Seeded random search and nested cross-validation (EXPERIMENTS §2.2, §3.2, §5).

The search scores every sampled configuration on a set of folds and keeps the best:
  * closed world: mean top-1 accuracy over the folds;
  * open world: AUPRC over the pooled validation predictions (threshold-free).
Ties go to the configuration drawn first.

`nested_cv` evaluates an attacker honestly: for each outer fold, the search runs on inner folds
built from that fold's training rows only, the best configuration is refit on the whole training
side, and only then is the outer test fold predicted.

All fits of one call (every outer fold × configuration × inner fold) run as one parallel batch of
processes. Each fit is single-threaded with a fixed seed, so the results don't depend on how many
processes run them.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np
from joblib import Parallel, delayed

from cipherpeek.models import metrics
from cipherpeek.models.algos import importances, make_estimator, sample_configs
from cipherpeek.models.config import Algo, AlgoConfig, ModelsConfig
from cipherpeek.models.cv import Fold
from cipherpeek.models.dataset import UNMONITORED

Objective = Literal["closed", "open"]


@dataclass(frozen=True)
class Problem:
    X: np.ndarray
    y: np.ndarray  # encoded labels, 0..len(classes)-1
    classes: tuple[str, ...]
    objective: Objective

    @classmethod
    def from_labels(cls, X: np.ndarray, labels: np.ndarray, objective: Objective) -> "Problem":
        classes = tuple(sorted(set(labels.tolist())))
        if objective == "open" and UNMONITORED not in classes:
            raise ValueError("an open-world problem needs the unmonitored class")
        return cls(X, np.searchsorted(classes, labels), classes, objective)

    @property
    def n_classes(self) -> int:
        return len(self.classes)

    @property
    def unmon(self) -> int:
        return self.classes.index(UNMONITORED)


@dataclass
class SearchResult:
    configs: list[dict[str, Any]]
    scores: list[float]
    best: int
    rows: np.ndarray  # validation rows (all folds, concatenated)
    fold_names: np.ndarray  # fold of each validation row
    proba: np.ndarray  # the best configuration's validation probabilities

    @property
    def best_params(self) -> dict[str, Any]:
        return self.configs[self.best]

    def summary(self, metric: str) -> dict[str, Any]:
        return {
            "metric": metric,
            "n_configs": len(self.configs),
            "best_index": self.best,
            "best_params": self.best_params,
            "scores": self.scores,
        }


@dataclass
class OuterFold:
    name: str
    test: np.ndarray
    proba: np.ndarray
    search: SearchResult
    importances: np.ndarray = field(repr=False)


def _fit_predict(
    X: np.ndarray,
    y: np.ndarray,
    train: np.ndarray,
    test: np.ndarray,
    algo: Algo,
    acfg: AlgoConfig,
    params: dict[str, Any],
    seed: int,
    n_classes: int,
    want_importance: bool,
) -> tuple[np.ndarray, np.ndarray | None]:
    model = make_estimator(algo, acfg, params, seed)
    model.fit(X[train], y[train])
    proba = np.asarray(model.predict_proba(X[test]), dtype=np.float64)
    if proba.shape != (len(test), n_classes):
        raise ValueError(f"predict_proba returned {proba.shape}, want {(len(test), n_classes)}")
    return proba, importances(model) if want_importance else None


def _score(problem: Problem, rows: np.ndarray, names: np.ndarray, proba: np.ndarray) -> float:
    y = problem.y[rows]
    if problem.objective == "closed":
        return float(
            np.mean([metrics.top_k(y[names == f], proba[names == f], 1) for f in np.unique(names)])
        )
    return metrics.pr_curve(y, proba, problem.unmon).auprc()


def search_metric(problem: Problem, mcfg: ModelsConfig) -> str:
    return (
        mcfg.search.closed_world_metric
        if problem.objective == "closed"
        else mcfg.search.open_world_metric
    )


def search_many(
    problem: Problem, fold_sets: dict[str, list[Fold]], algo: Algo, mcfg: ModelsConfig
) -> dict[str, SearchResult]:
    """Run one search per fold set (e.g. per outer fold) in a single parallel batch."""
    acfg = mcfg.algos[algo]
    configs = sample_configs(acfg.space, mcfg.search.n_iter, mcfg.seeds.search)
    tasks = [
        (key, ci, f)
        for key, folds in fold_sets.items()
        for ci in range(len(configs))
        for f in folds
    ]
    outs = Parallel(n_jobs=mcfg.search.n_jobs)(
        delayed(_fit_predict)(
            problem.X,
            problem.y,
            f.train,
            f.test,
            algo,
            acfg,
            configs[ci],
            mcfg.seeds.model,
            problem.n_classes,
            False,
        )
        for _, ci, f in tasks
    )
    by_config: dict[tuple[str, int], list[np.ndarray]] = {}
    for (key, ci, _), (proba, _) in zip(tasks, outs, strict=True):
        by_config.setdefault((key, ci), []).append(proba)  # tasks are in fold order
    results: dict[str, SearchResult] = {}
    for key, folds in fold_sets.items():
        rows = np.concatenate([f.test for f in folds])
        names = np.concatenate([np.full(len(f.test), f.name) for f in folds])
        probas = [np.vstack(by_config[key, ci]) for ci in range(len(configs))]
        scores = [_score(problem, rows, names, p) for p in probas]
        best = int(np.argmax(scores))
        results[key] = SearchResult(configs, scores, best, rows, names, probas[best])
    return results


def nested_cv(
    problem: Problem,
    outer: list[Fold],
    inner_of: Callable[[Fold], list[Fold]],
    algo: Algo,
    mcfg: ModelsConfig,
) -> list[OuterFold]:
    searches = search_many(problem, {o.name: inner_of(o) for o in outer}, algo, mcfg)
    acfg = mcfg.algos[algo]
    refits = Parallel(n_jobs=mcfg.search.n_jobs)(
        delayed(_fit_predict)(
            problem.X,
            problem.y,
            o.train,
            o.test,
            algo,
            acfg,
            searches[o.name].best_params,
            mcfg.seeds.model,
            problem.n_classes,
            True,
        )
        for o in outer
    )
    return [
        OuterFold(o.name, o.test, proba, searches[o.name], imp)
        for o, (proba, imp) in zip(outer, refits, strict=True)
    ]


def fit(problem: Problem, rows: np.ndarray, algo: Algo, mcfg: ModelsConfig, params: dict) -> Any:
    """Fit one model in this process (the final model for the registry)."""
    model = make_estimator(algo, mcfg.algos[algo], params, mcfg.seeds.model)
    model.fit(problem.X[rows], problem.y[rows])
    return model
