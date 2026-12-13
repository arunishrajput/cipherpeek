"""Exp 4: monitored vs background browsing, open world, Mode 0 (task 4.8, EXPERIMENTS "Exp 4").

Classes: the monitored sites + `unmonitored`. Nested CV over the site-disjoint open-world folds
(EXPERIMENTS §2.3): the search (AUPRC) and the operating threshold τ (best F1) are chosen on inner
folds built from the outer fold's training side only; the outer test fold is then scored
threshold-free (AUPRC) and at that τ (TPR, FPR, precision, F1). The pooled out-of-fold PR curve
gives AUPRC and FPR @ the target TPR. Outputs: `results/exp4/metrics.json`,
`pr_curve_<algo>.png`.

The τ the live models use is chosen by the same rule on all rounds by `cipherpeek train` and
stored in each model's meta (ARCHITECTURE §13).
"""

from pathlib import Path
from typing import Any

import numpy as np

from cipherpeek.common.paths import results_dir
from cipherpeek.common.provenance import write_json
from cipherpeek.eval import plots
from cipherpeek.eval.config import Exp4Config, Variant
from cipherpeek.eval.harness import Datasets, mean_std, provenance, rel, variant_info
from cipherpeek.features import tabular
from cipherpeek.models import cv, metrics
from cipherpeek.models.config import ModelsConfig
from cipherpeek.models.dataset import UNMONITORED
from cipherpeek.models.search import OuterFold, Problem, nested_cv, search_metric

QUESTION = (
    "Can the observer tell loads of the monitored sites apart from background browsing of "
    "sites it has never seen, and name the right site?"
)
ALGO_NAMES = {"rf": "Random Forest", "xgb": "XGBoost"}
FOLD_KEYS = ["auprc", "tpr", "fpr", "precision", "f1", "unknown_rate_monitored"]


def _curve_json(c: metrics.PRCurve) -> dict[str, list[float]]:
    return {
        "thresholds": c.thresholds.tolist(),
        "tpr": c.tpr.tolist(),
        "fpr": c.fpr.tolist(),
        "precision": c.precision.tolist(),
    }


def _variant_result(
    problem: Problem,
    res: list[OuterFold],
    tpr_target: float,
    metric: str,
    site_ids: np.ndarray,
) -> dict[str, Any]:
    unmon, y = problem.unmon, problem.y
    folds = []
    false_pos: dict[str, dict[str, Any]] = {}
    pooled = np.zeros((len(y), problem.n_classes))
    for o in res:
        pooled[o.test] = o.proba
        op = metrics.pr_curve(y[o.search.rows], o.search.proba, unmon).best_f1()
        test_curve = metrics.pr_curve(y[o.test], o.proba, unmon)
        at = metrics.at_threshold(y[o.test], o.proba, unmon, op["threshold"])
        pred, score = metrics.ow_decision(o.proba, unmon)
        for row, p, sc in zip(o.test, pred, score, strict=True):
            if y[row] != unmon:
                continue
            entry = false_pos.setdefault(str(site_ids[row]), {"n": 0, "flagged": 0, "as": {}})
            entry["n"] += 1
            if sc >= op["threshold"]:
                entry["flagged"] += 1
                entry["as"][problem.classes[p]] = entry["as"].get(problem.classes[p], 0) + 1
        folds.append(
            {
                "fold": o.name,
                "n_test_monitored": int(np.sum(y[o.test] != unmon)),
                "n_test_unmonitored": int(np.sum(y[o.test] == unmon)),
                "threshold": op["threshold"],
                "inner_f1_at_threshold": op["f1"],
                "auprc": test_curve.auprc(),
                "fpr_at_tpr": test_curve.fpr_at_tpr(tpr_target),
                **at,
                "best_params": o.search.best_params,
                "inner_score": o.search.scores[o.search.best],
            }
        )
    curve = metrics.pr_curve(y, pooled, unmon)
    fpr = curve.fpr_at_tpr(tpr_target)
    return {
        "pooled": {
            "auprc": curve.auprc(),
            "fpr_at_tpr": {
                "target_tpr": tpr_target,
                "fpr": fpr,
                "reached": fpr is not None,
                "max_tpr": curve.max_tpr(),
            },
            "n_monitored": curve.n_monitored,
            "n_unmonitored": curve.n_unmonitored,
        },
        "folds": folds,
        **mean_std([{k: f[k] for k in FOLD_KEYS} for f in folds]),
        "background_sites_flagged": {
            site: {**e, "as": dict(sorted(e["as"].items()))}
            for site, e in sorted(false_pos.items())
            if e["flagged"]
        },
        "curve": _curve_json(curve),
        "search": {"metric": metric, "n_configs": len(res[0].search.configs)},
    }


def run(
    cfg: Exp4Config,
    mcfg: ModelsConfig,
    out_dir: Path | None = None,
    data: Path | None = None,
    cache: Path | None = None,
) -> dict[str, Any]:
    out_dir = out_dir or results_dir() / "exp4"
    sets = Datasets(cfg.selector.selector(), mcfg, data, cache)
    base = sets.get(Variant())
    labels = base.labels(open_world=True)
    classes = tuple(sorted(set(labels.tolist())))
    y = np.searchsorted(classes, labels)
    rounds = sorted(set(base.rounds.tolist()))
    groups = cv.unmonitored_groups(
        base.site_ids[base.kinds == "unmonitored"], len(rounds), mcfg.seeds.cv
    )
    outer = cv.open_world_folds(base.rounds, base.kinds, base.site_ids, labels, groups)

    def inner_of(o: cv.Fold) -> list[cv.Fold]:
        return cv.open_world_folds(
            base.rounds, base.kinds, base.site_ids, labels, groups, subset=o.train
        )

    results: dict[str, dict[str, Any]] = {}
    for algo in cfg.algos:
        results[algo] = {}
        for vname, variant in cfg.variants.items():
            d = sets.get(variant)
            cols = tabular.columns(variant.groups())
            problem = Problem(d.X[:, cols], y, classes, "open")
            res = nested_cv(problem, outer, inner_of, algo, mcfg)
            results[algo][vname] = {
                **variant_info(variant, d, len(cols)),
                **_variant_result(
                    problem, res, cfg.tpr_target, search_metric(problem, mcfg), base.site_ids
                ),
            }
    report = {
        "provenance": provenance("exp4", base, mcfg),
        "question": QUESTION,
        "classes": list(classes),
        "unmonitored_class": UNMONITORED,
        "rounds": rounds,
        "unmonitored_groups": {s: int(g) for s, g in sorted(groups.items())},
        "split": "fold i tests on the monitored traces of round i plus every trace of the "
        "unmonitored sites in group i; it trains on the traces that are neither in round i nor "
        "in group i (EXPERIMENTS §2.3). Inner folds repeat this on the training side only",
        "unknown_rule": "unknown if the argmax is the unmonitored class or the highest "
        "monitored probability is below the threshold (EXPERIMENTS §3.2)",
        "threshold_rule": "per outer fold: the best-F1 threshold on its inner validation folds "
        "(never the test fold)",
        "std": "sample standard deviation over the outer folds (ddof=1)",
        "pooled": "metrics over all out-of-fold predictions (each trace predicted once)",
        "background_sites_flagged": "per unmonitored site with any trace predicted as a "
        "monitored site at its fold's threshold: traces, how many were flagged, and as which site",
        "results": results,
    }
    figures = [_figure(report, algo, cfg, out_dir) for algo in cfg.algos]
    report["figures"] = [rel(Path(f)) for f in figures]
    write_json(out_dir / "metrics.json", report)
    return report


def _figure(report: dict[str, Any], algo: str, cfg: Exp4Config, out_dir: Path) -> str:
    curves = []
    for vname, r in report["results"][algo].items():
        name = f"{vname} (AUPRC {r['pooled']['auprc']:.3f})"
        curves.append(
            {"name": name, "tpr": r["curve"]["tpr"], "precision": r["curve"]["precision"]}
        )
    first = next(iter(report["results"][algo].values()))["pooled"]
    sub = (
        f"{report['provenance']['data_selector']['mode_tag']} · {len(report['classes']) - 1} "
        f"monitored sites + {len(report['unmonitored_groups'])} unseen background sites\n"
        f"pooled over {len(report['rounds'])} folds: {first['n_monitored']} monitored, "
        f"{first['n_unmonitored']} background traces"
    )
    return plots.pr_curves(
        curves,
        cfg.tpr_target,
        f"Exp 4 · open world · {ALGO_NAMES[algo]}",
        sub,
        report["provenance"]["label"],
        out_dir / f"pr_curve_{algo}.png",
    )
