"""Training the registered attacker models (task 4.5, `cipherpeek train`).

For one (env, mode tag) and each algorithm, two models are trained: `final` on whole traces and
`early` on `truncate(trace, early_n)`. Both are open-world models: the monitored sites plus the
`unmonitored` class, which the live unknown rule needs.

Procedure per model (EXPERIMENTS §2.3, §3.2, §5):
  1. seeded random search, scored by AUPRC on the open-world folds of all rounds;
  2. operating threshold τ = the best-F1 threshold on those validation folds (never on data the
     model is later evaluated on: honest test metrics come from the nested CV in Exp 4);
  3. refit on all rounds with the best configuration, save to the registry.

A model may use only some feature groups (P11: the timing-free "no calibration" variant). It is
then saved as a pipeline that picks its columns from the full feature vector, so the live
observer feeds every model the same `tabular.extract` output. The groups enter the model id.
"""

from collections.abc import Collection
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import sklearn
import xgboost
from sklearn.compose import ColumnTransformer
from sklearn.pipeline import Pipeline

from cipherpeek import __version__
from cipherpeek.common.paths import data_dir
from cipherpeek.common.provenance import git_sha, utc_now
from cipherpeek.features import tabular
from cipherpeek.models import cv, metrics, registry
from cipherpeek.models.config import Algo, ModelsConfig
from cipherpeek.models.dataset import UNMONITORED, Dataset, Selector, load
from cipherpeek.models.search import Problem, fit, search_many, search_metric

THRESHOLD_RULE = (
    "max F1 of the open-world unknown rule on the pooled validation folds of the training data "
    "(EXPERIMENTS §3.2)"
)
CV_METRICS = ["results/exp4/metrics.json", "results/exp1/metrics.json"]


def open_world_problem(
    d: Dataset, mcfg: ModelsConfig
) -> tuple[Problem, dict[str, int], list[cv.Fold]]:
    labels = d.labels(open_world=True)
    problem = Problem.from_labels(d.X, labels, "open")
    unmon_sites = d.site_ids[d.kinds == "unmonitored"]
    groups = cv.unmonitored_groups(unmon_sites, len(set(d.rounds)), mcfg.seeds.cv)
    folds = cv.open_world_folds(d.rounds, d.kinds, d.site_ids, labels, groups)
    return problem, groups, folds


def library_versions() -> dict[str, str]:
    return {
        "cipherpeek": __version__,
        "sklearn": sklearn.__version__,
        "xgboost": xgboost.__version__,
        "numpy": np.__version__,
    }


def keep_columns(model: Any, cols: np.ndarray) -> Pipeline:
    """`model` behind a column picker: it takes the full feature vector, uses only `cols`."""
    pick = ColumnTransformer([("keep", "passthrough", cols.tolist())], remainder="drop")
    pick.fit(np.zeros((1, len(tabular.FEATURE_NAMES))))
    return Pipeline([("columns", pick), ("model", model)])


def train_one(
    d: Dataset,
    algo: Algo,
    stage: registry.Stage,
    mcfg: ModelsConfig,
    groups: Collection[str] | None = None,
) -> tuple[Any, dict[str, Any]]:
    """`groups`: the feature groups the model may use (None: all, the default models)."""
    cols = tabular.columns(groups) if groups is not None else None
    problem, _, folds = open_world_problem(
        replace(d, X=d.X[:, cols]) if cols is not None else d, mcfg
    )
    res = search_many(problem, {"all": folds}, algo, mcfg)["all"]
    op = metrics.pr_curve(problem.y[res.rows], res.proba, problem.unmon).best_f1()
    model = fit(problem, np.arange(len(d)), algo, mcfg, res.best_params)
    if cols is not None:
        model = keep_columns(model, cols)
    mode_tag = d.selector.mode_tag
    attacker = registry.attacker_kind(mode_tag)
    seeds = mcfg.seeds.model_dump()
    inputs = {
        "data_hash": d.data_hash,
        "feature": d.feature_version,
        "segmenter": d.segmenter_version,
        "truncate_n": d.truncate_n,
        "params": res.best_params,
        "seeds": seeds,
        "selector": d.selector.as_dict(),
    }
    if groups is not None:  # only then, so the default models keep their ids
        inputs["feature_groups"] = list(tabular.check_groups(groups))
    model_id = registry.make_model_id(mode_tag, attacker, algo, stage, inputs)
    meta = {
        "model_id": model_id,
        "created_at": utc_now(),
        "git_sha": git_sha(),
        "algo": algo,
        "stage": stage,
        "truncate_n": d.truncate_n,
        "attacker": attacker,
        "train_mode_tag": mode_tag,
        **d.provenance(),
        "versions": {
            "feature": d.feature_version,
            "segmenter": d.segmenter_version,
            **library_versions(),
        },
        "feature_names": list(tabular.FEATURE_NAMES),
        **({"feature_groups": inputs["feature_groups"]} if groups is not None else {}),
        "classes": list(problem.classes),
        "unmonitored_class": UNMONITORED,
        "open_world": {
            "threshold": op["threshold"],
            "rule": THRESHOLD_RULE,
            "validation_at_threshold": {k: v for k, v in op.items() if k != "threshold"},
            "folds": sorted({f.name for f in folds}),
        },
        "params": res.best_params,
        "search": res.summary(search_metric(problem, mcfg)),
        "seeds": seeds,
        "cv_metrics": CV_METRICS,
    }
    return model, meta


def train(
    selector: Selector,
    algos: list[Algo],
    mcfg: ModelsConfig,
    data: Path | None = None,
    cache: Path | None = None,
    root: Path | None = None,
    groups: Collection[str] | None = None,
) -> list[dict[str, Any]]:
    """Train final + early models for each algo; save them; returns their metas."""
    metas = []
    for stage, n in (("final", None), ("early", mcfg.early_n)):
        d = load(selector, data=data or data_dir(), cache=cache, truncate_n=n)
        for algo in algos:
            model, meta = train_one(d, algo, stage, mcfg, groups)
            registry.save(model, meta, root)
            metas.append(meta)
    return metas


def live_entries(metas: list[dict[str, Any]]) -> list[registry.LiveEntry]:
    by_key: dict[tuple[str, str, str], dict[str, str]] = {}
    for m in metas:
        by_key.setdefault((m["train_mode_tag"], m["attacker"], m["algo"]), {})[m["stage"]] = m[
            "model_id"
        ]
    return [
        registry.LiveEntry(mode_tag=k[0], attacker=k[1], algo=k[2], **v)  # type: ignore[arg-type]
        for k, v in sorted(by_key.items())
    ]
