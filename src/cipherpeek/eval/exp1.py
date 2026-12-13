"""Exp 1: closed-world identification with zero decryption, Mode 0 (task 4.7, EXPERIMENTS "Exp 1").

For each algorithm and variant (all features / timing group off / early prefix), a nested
leave-one-round-out CV: the seeded search runs on inner LORO folds of the four training rounds,
the best configuration is refit on them, and the held-out round is predicted. Per-fold top-1,
top-3 and macro-F1, their mean ± std, and pooled out-of-fold values go to
`results/exp1/metrics.json`; the pooled confusion matrix and the fold-averaged feature
importances of the full-feature models go to PNG (+ JSON for importances).
"""

from pathlib import Path
from typing import Any

import numpy as np

from cipherpeek.common.paths import results_dir
from cipherpeek.common.provenance import write_json
from cipherpeek.eval import plots
from cipherpeek.eval.config import Exp1Config, Variant
from cipherpeek.eval.harness import Datasets, mean_std, provenance, rel, variant_info
from cipherpeek.features import tabular
from cipherpeek.models import cv, metrics
from cipherpeek.models.algos import IMPORTANCE_KIND
from cipherpeek.models.config import ModelsConfig
from cipherpeek.models.search import OuterFold, Problem, fit, nested_cv, search_metric

QUESTION = "How accurately can sites be identified from (t, direction, length) alone?"
ALGO_NAMES = {"rf": "Random Forest", "xgb": "XGBoost"}


def _pooled(problem: Problem, outer: list[OuterFold]) -> np.ndarray:
    proba = np.zeros((len(problem.y), problem.n_classes))
    for o in outer:
        proba[o.test] = o.proba
    return proba


def _variant_result(problem: Problem, res: list[OuterFold], metric: str) -> dict[str, Any]:
    folds = []
    for o in res:
        m = metrics.closed_world(problem.y[o.test], o.proba, problem.n_classes)
        folds.append(
            {
                "fold": o.name,
                "n_test": len(o.test),
                **m,
                "best_params": o.search.best_params,
                "inner_score": o.search.scores[o.search.best],
            }
        )
    keys = ["top1", "top3", "macro_f1"]
    pooled = metrics.closed_world(problem.y, _pooled(problem, res), problem.n_classes)
    return {
        "folds": folds,
        **mean_std([{k: f[k] for k in keys} for f in folds]),
        "pooled": pooled,
        "search": {"metric": metric, "n_configs": len(res[0].search.configs)},
    }


def run(
    cfg: Exp1Config,
    mcfg: ModelsConfig,
    out_dir: Path | None = None,
    data: Path | None = None,
    cache: Path | None = None,
) -> dict[str, Any]:
    out_dir = out_dir or results_dir() / "exp1"
    if "full" not in cfg.variants:
        raise ValueError("exp1 needs a 'full' variant (confusion + importance are drawn from it)")
    sets = Datasets(cfg.selector.selector(), mcfg, data, cache)
    base = sets.get(Variant())
    labels = base.labels(open_world=False)
    classes = tuple(sorted(set(labels.tolist())))
    y = np.searchsorted(classes, labels)
    outer = cv.loro_folds(base.rounds, labels)

    def inner_of(o: cv.Fold) -> list[cv.Fold]:
        return cv.loro_folds(base.rounds, labels, subset=o.train)

    results: dict[str, dict[str, Any]] = {}
    controls: dict[str, Any] = {}
    confusion: dict[str, Any] = {}
    importance: dict[str, Any] = {}
    figures: list[str] = []
    for algo in cfg.algos:
        results[algo] = {}
        for vname, variant in cfg.variants.items():
            d = sets.get(variant)
            cols = tabular.columns(variant.groups())
            problem = Problem(d.X[:, cols], y, classes, "closed")
            res = nested_cv(problem, outer, inner_of, algo, mcfg)
            results[algo][vname] = {
                **variant_info(variant, d, len(cols)),
                **_variant_result(problem, res, search_metric(problem, mcfg)),
            }
            if vname != "full":
                continue
            controls[algo] = _shuffled_labels(problem, outer, res, algo, mcfg)
            cm = metrics.confusion(y, _pooled(problem, res), len(classes))
            confusion[algo] = {"variant": vname, "labels": list(classes), "matrix": cm.tolist()}
            imp = np.vstack([o.importances for o in res])
            names = list(tabular.feature_names(variant.groups()))
            importance[algo] = _importance(names, imp, algo)
    report = {
        "provenance": provenance("exp1", base, mcfg),
        "question": QUESTION,
        "classes": list(classes),
        "rounds": sorted(set(base.rounds.tolist())),
        "cv": "nested leave-one-round-out (outer: one fold per round; inner: LORO on the "
        "training rounds, used for the hyperparameter search only)",
        "std": "sample standard deviation over the outer folds (ddof=1)",
        "pooled": "metrics over all out-of-fold predictions (each trace predicted once)",
        "results": results,
        "controls": {
            "shuffled_labels": {
                "what": "each outer fold's best configuration (all features) refit on the "
                "same training traces with their labels randomly permuted, then scored on the "
                "untouched test round. Near chance means the pipeline can't learn labels from "
                "anything but the traffic features (e.g. row order or split structure)",
                "chance_top1": 1 / len(classes),
                **controls,
            }
        },
        "confusion": confusion,
    }
    for algo in cfg.algos:
        figures += _figures(report, importance.get(algo), algo, cfg, out_dir)
        imp_path = out_dir / f"feature_importance_{algo}.json"
        write_json(imp_path, {"provenance": report["provenance"], **importance[algo]})
    report["figures"] = [rel(Path(f)) for f in figures]
    report["files"] = [rel(out_dir / f"feature_importance_{a}.json") for a in cfg.algos]
    write_json(out_dir / "metrics.json", report)
    return report


def _shuffled_labels(
    problem: Problem, outer: list[cv.Fold], res: list[OuterFold], algo: str, mcfg: ModelsConfig
) -> dict[str, Any]:
    rng = np.random.default_rng(mcfg.seeds.cv)
    folds = []
    for o, r in zip(outer, res, strict=True):
        y_perm = problem.y.copy()
        y_perm[o.train] = rng.permutation(problem.y[o.train])
        shuffled = Problem(problem.X, y_perm, problem.classes, "closed")
        model = fit(shuffled, o.train, algo, mcfg, r.search.best_params)  # type: ignore[arg-type]
        proba = np.asarray(model.predict_proba(problem.X[o.test]))
        folds.append({"fold": o.name, "top1": metrics.top_k(problem.y[o.test], proba, 1)})
    return {"folds": folds, **mean_std([{"top1": f["top1"]} for f in folds])}


def _importance(names: list[str], imp: np.ndarray, algo: str) -> dict[str, Any]:
    mean, std = imp.mean(axis=0), imp.std(axis=0, ddof=1)
    groups = [n.split(".")[0] for n in names]
    group_names = [g for g in tabular.GROUPS if g in groups]
    sums = {
        g: float(sum(m for m, gg in zip(mean, groups, strict=True) if gg == g)) for g in group_names
    }
    order = np.argsort(-mean, kind="stable")
    return {
        "algo": algo,
        "variant": "full",
        "kind": IMPORTANCE_KIND[algo],
        "aggregation": "normalised per fold model (sum 1), then mean and sample std over the "
        "outer folds",
        "features": [
            {"name": names[i], "group": groups[i], "mean": float(mean[i]), "std": float(std[i])}
            for i in order
        ],
        "groups": dict(sorted(sums.items(), key=lambda kv: -kv[1])),
        "groups_note": "a group's share is the sum of its features' importances, so groups "
        "with more features (cumul has the most) tend to get a larger share",
    }


def _figures(
    report: dict[str, Any], imp: dict[str, Any] | None, algo: str, cfg: Exp1Config, out_dir: Path
) -> list[str]:
    label = report["provenance"]["label"]
    full = report["results"][algo]["full"]
    m, s = full["mean"], full["std"]
    sub = (
        f"{report['provenance']['data_selector']['mode_tag']}, {len(report['classes'])} sites, "
        f"pooled over {len(report['rounds'])} LORO folds · top-1 {m['top1']:.3f} ± {s['top1']:.3f}"
    )
    out = [
        plots.confusion(
            np.array(report["confusion"][algo]["matrix"]),
            report["confusion"][algo]["labels"],
            f"Exp 1 · closed-world confusion · {ALGO_NAMES[algo]}, all features",
            sub,
            label,
            out_dir / f"confusion_{algo}.png",
        )
    ]
    if imp is not None:
        feats = imp["features"]
        names = [f["name"] for f in feats]
        mean = np.array([f["mean"] for f in feats])
        std = np.array([f["std"] for f in feats])
        out.append(
            plots.importance(
                names,
                mean,
                std,
                list(imp["groups"]),
                np.array(list(imp["groups"].values())),
                cfg.importance_top_k,
                f"Exp 1 · feature importance · {ALGO_NAMES[algo]} ({imp['kind']})",
                f"all-feature models of the {len(report['rounds'])} outer folds",
                label,
                out_dir / f"feature_importance_{algo}.png",
            )
        )
    return out
