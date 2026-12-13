"""Exp 2: does naive padding survive a retrained attacker? (Mode 1, task 7.8, EXPERIMENTS "Exp 2").

Closed world, monitored sites, per algorithm:
- `m0_loro`: the attacker on undefended traffic, nested leave-one-round-out on m0 (the same
  seeded procedure as Exp 1's `full` variant, repeated here as the "no defense" reference);
- `zero_shot`: the baseline attacker. Its configuration is searched on m0's LORO folds, refit on
  every m0 round, and applied unchanged to every Mode 1 trace (reported per m1 round and pooled);
- `aware`: the defense-aware attacker, nested LORO on the Mode 1 traces;
- drop = m0_loro − zero_shot and rebound = aware − zero_shot, from the measured top-1 means;
- a shuffled-label control on the aware folds, and the feature-group importance shift m0 → m1.
Overhead of Mode 1 from the same index lines (EXPERIMENTS §3.4) → `overhead_m1.json`.
"""

import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np

from cipherpeek.common import index
from cipherpeek.common.index import IndexRecord
from cipherpeek.common.paths import data_dir, results_dir
from cipherpeek.common.provenance import write_json
from cipherpeek.eval import plots
from cipherpeek.eval.config import Exp2Config
from cipherpeek.eval.exp1 import ALGO_NAMES, _importance, _shuffled_labels, _variant_result
from cipherpeek.eval.harness import mean_std, provenance, rel
from cipherpeek.features import tabular
from cipherpeek.models import cv, metrics
from cipherpeek.models.config import ModelsConfig
from cipherpeek.models.dataset import Dataset, load, select_records
from cipherpeek.models.search import Problem, fit, nested_cv, search_many, search_metric

QUESTION = "Does naive padding (Mode 1) survive an attacker who retrains on padded traffic?"
KEYS = ("top1", "top3", "macro_f1")


def _problem(d: Dataset, classes: tuple[str, ...]) -> Problem:
    return Problem(d.X, np.searchsorted(classes, d.labels(open_world=False)), classes, "closed")


def _loro(d: Dataset, p: Problem, algo: str, mcfg: ModelsConfig) -> tuple[dict, list]:
    labels = d.labels(open_world=False)
    outer = cv.loro_folds(d.rounds, labels)
    res = nested_cv(p, outer, lambda o: cv.loro_folds(d.rounds, labels, subset=o.train), algo, mcfg)
    return _variant_result(p, res, search_metric(p, mcfg)), res


def _zero_shot(
    d0: Dataset, p0: Problem, d1: Dataset, p1: Problem, algo: str, mcfg: ModelsConfig
) -> dict[str, Any]:
    folds = cv.loro_folds(d0.rounds, d0.labels(open_world=False))
    search = search_many(p0, {"m0": folds}, algo, mcfg)["m0"]
    model = fit(p0, np.arange(len(p0.y)), algo, mcfg, search.best_params)
    proba = np.asarray(model.predict_proba(p1.X), dtype=np.float64)
    rounds = []
    for rid in sorted(set(d1.rounds.tolist())):
        rows = d1.rounds == rid
        rounds.append(
            {
                "round": rid,
                "n_test": int(rows.sum()),
                **metrics.closed_world(p1.y[rows], proba[rows], p1.n_classes),
            }
        )
    return {
        "train": "every m0 round; configuration searched on m0's LORO folds",
        "test": "every Mode 1 trace (never seen in training or search)",
        "rounds": rounds,
        **mean_std([{k: r[k] for k in KEYS} for r in rounds]),
        "pooled": metrics.closed_world(p1.y, proba, p1.n_classes),
        "confusion": metrics.confusion(p1.y, proba, p1.n_classes).tolist(),
        "search": {
            "metric": search_metric(p0, mcfg),
            "n_configs": len(search.configs),
            "best_params": search.best_params,
            "inner_score": search.scores[search.best],
        },
    }


def run(
    cfg: Exp2Config,
    mcfg: ModelsConfig,
    out_dir: Path | None = None,
    data: Path | None = None,
    cache: Path | None = None,
) -> dict[str, Any]:
    out_dir = out_dir or results_dir() / "exp2"
    data = data or data_dir()
    d0 = load(cfg.baseline.selector(), data=data, cache=cache)
    d1 = load(cfg.defended.selector(), data=data, cache=cache)
    classes = tuple(sorted(set(d0.labels(open_world=False).tolist())))
    if tuple(sorted(set(d1.labels(open_world=False).tolist()))) != classes:
        raise ValueError("the m0 and Mode 1 selections must contain the same monitored sites")
    p0, p1 = _problem(d0, classes), _problem(d1, classes)
    names = list(tabular.feature_names())
    results: dict[str, Any] = {}
    importance: dict[str, Any] = {}
    for algo in cfg.algos:
        ref, ref_folds = _loro(d0, p0, algo, mcfg)
        aware, aware_folds = _loro(d1, p1, algo, mcfg)
        zero = _zero_shot(d0, p0, d1, p1, algo, mcfg)
        top1 = {k: v["mean"]["top1"] for k, v in (("m0", ref), ("zero", zero), ("aware", aware))}
        results[algo] = {
            "m0_loro": ref,
            "zero_shot": zero,
            "aware": aware,
            "drop_top1": top1["m0"] - top1["zero"],
            "rebound_top1": top1["aware"] - top1["zero"],
            "controls": {
                "shuffled_labels_aware": _shuffled_labels(
                    p1,
                    cv.loro_folds(d1.rounds, d1.labels(open_world=False)),
                    aware_folds,
                    algo,
                    mcfg,
                )
            },
        }
        importance[algo] = {
            "m0": _importance(names, np.vstack([o.importances for o in ref_folds]), algo),
            "m1": _importance(names, np.vstack([o.importances for o in aware_folds]), algo),
        }
    prov = provenance("exp2", d1, mcfg)
    prov["baseline_selector"] = d0.selector.as_dict()
    prov["baseline_data_hash"] = d0.data_hash
    report: dict[str, Any] = {
        "provenance": prov,
        "question": QUESTION,
        "classes": list(classes),
        "chance_top1": 1 / len(classes),
        "rounds": {"m0": sorted(set(d0.rounds.tolist())), "m1": sorted(set(d1.rounds.tolist()))},
        "cv": "nested leave-one-round-out for m0_loro and aware (inner LORO: search only); "
        "zero_shot is trained on all m0 rounds and tested on all Mode 1 traces",
        "std": "sample standard deviation over outer folds (LORO) or over Mode 1 rounds "
        "(zero_shot), ddof=1",
        "drop_rebound": "drop = m0_loro − zero_shot, rebound = aware − zero_shot (top-1 means)",
        "results": results,
        "importance_groups": {
            a: {s: imp[s]["groups"] for s in ("m0", "m1")} for a, imp in importance.items()
        },
    }
    overhead_doc = overhead(data, cfg)
    write_json(out_dir / "overhead_m1.json", overhead_doc)
    for algo in cfg.algos:
        write_json(
            out_dir / f"feature_importance_{algo}.json",
            {"provenance": prov, **importance[algo]},
        )
    figs = [_drop_rebound(report, cfg, out_dir), _importance_shift(report, cfg, out_dir)]
    report["figures"] = [rel(Path(f)) for f in figs]
    report["files"] = [rel(out_dir / "overhead_m1.json")] + [
        rel(out_dir / f"feature_importance_{a}.json") for a in cfg.algos
    ]
    report["overhead_summary"] = overhead_doc["summary"]
    write_json(out_dir / "metrics.json", report)
    return report


# --- overhead (EXPERIMENTS §3.4) -----------------------------------------------------------------


def _med(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


def _rel_change(new: float | None, old: float | None) -> float | None:
    if new is None or old is None or old <= 0:
        return None
    return (new - old) / old


def _framing_bo(r: IndexRecord) -> float | None:
    """The live gauge's quantity for one visit: (wire − real) / real frame bytes, both ways."""
    c = r.tunnel_counters or {}
    keys = ("up_real", "up_wire", "down_real", "down_wire")
    if not all(k in c for k in keys):
        return None
    real = c["up_real"] + c["down_real"]
    return None if real <= 0 else (c["up_wire"] + c["down_wire"] - real) / real


def _per_site(recs: list[IndexRecord]) -> dict[str, dict[str, Any]]:
    by: dict[str, list[IndexRecord]] = defaultdict(list)
    for r in recs:
        by[r.site_id].append(r)
    out = {}
    for site, rs in sorted(by.items()):
        out[site] = {
            "n": len(rs),
            "bytes_total": _med([float(r.bytes_out + r.bytes_in) for r in rs]),
            "bytes_up": _med([float(r.bytes_out) for r in rs]),
            "bytes_down": _med([float(r.bytes_in) for r in rs]),
            "packets": _med([float(r.n_packets) for r in rs]),
            "page_load_ms": _med([r.page_load_ms for r in rs if r.page_load_ms is not None]),
            "duration_s": _med([r.duration_s for r in rs if r.duration_s is not None]),
            "framing_bo": _med([b for r in rs if (b := _framing_bo(r)) is not None]),
            "shaping_delay_ms": _med(
                [r.shaping_delay_ms for r in rs if r.shaping_delay_ms is not None]
            ),
        }
    return out


def _window(recs: list[IndexRecord]) -> dict[str, str]:
    times = sorted(r.collected_at for r in recs)
    return {"first": times[0], "last": times[-1]}


def overhead(data: Path, cfg: Exp2Config) -> dict[str, Any]:
    r0 = select_records(data, cfg.baseline.selector())
    r1 = select_records(data, cfg.defended.selector())
    s0, s1 = _per_site(r0), _per_site(r1)
    sites = sorted(set(s0) & set(s1))
    rows = {}
    for s in sites:
        a, b = s0[s], s1[s]
        rows[s] = {
            "n": {"m0": a["n"], "m1": b["n"]},
            "medians": {"m0": a, "m1": b},
            "bo_total": _rel_change(b["bytes_total"], a["bytes_total"]),
            "bo_up": _rel_change(b["bytes_up"], a["bytes_up"]),
            "bo_down": _rel_change(b["bytes_down"], a["bytes_down"]),
            "packets_change": _rel_change(b["packets"], a["packets"]),
            "to_page_load": _rel_change(b["page_load_ms"], a["page_load_ms"]),
            "to_wire": _rel_change(b["duration_s"], a["duration_s"]),
            "framing_bo_m1": b["framing_bo"],
        }
    keys = ("bo_total", "bo_up", "bo_down", "packets_change", "to_page_load", "to_wire")
    summary: dict[str, Any] = {}
    for k in (*keys, "framing_bo_m1"):
        vals = [v[k] for v in rows.values() if v[k] is not None]
        summary[k] = {
            "mean_over_sites": float(np.mean(vals)) if vals else None,
            "median_over_sites": float(np.median(vals)) if vals else None,
            "n_sites": len(vals),
        }
    delays = [r.shaping_delay_ms for r in r1 if r.shaping_delay_ms is not None]
    summary["shaping_delay_ms_m1"] = {
        "max_over_visits": max(delays) if delays else None,
        "n_visits": len(delays),
    }
    return {
        "provenance": {
            "experiment": "exp2-overhead-m1",
            "label": "LIVE",
            "data_selector": {
                "m0": cfg.baseline.selector().as_dict(),
                "m1": cfg.defended.selector().as_dict(),
            },
            "data_hash": {"m0": index.data_hash(data, r0), "m1": index.data_hash(data, r1)},
            "n_traces": {"m0": len(r0), "m1": len(r1)},
            "collected": {"m0": _window(r0), "m1": _window(r1)},
        },
        "what": "per site, the relative change of the median over OK traces, Mode 1 vs Mode 0 "
        "(EXPERIMENTS §3.4). bytes = TCP payload bytes of the trace as the observer recorded it "
        "(bytes_out = up, bytes_in = down); to_page_load from Navigation Timing; to_wire from the "
        "trace duration; framing_bo_m1 = median per visit of (wire − real) / real frame bytes "
        "from the client's counters (the live gauge's quantity, 0 in Mode 0 by construction)",
        "caveat": "m0 and Mode 1 were collected in different sessions (see provenance.collected), "
        "so time overheads mix the defense's cost with network and site drift between them; the "
        "fair TO comes from the interleaved overhead dataset (P9)",
        "sites": rows,
        "summary": summary,
    }


# --- figures -------------------------------------------------------------------------------------


def _drop_rebound(report: dict[str, Any], cfg: Exp2Config, out_dir: Path) -> str:
    import matplotlib.pyplot as plt

    bars = [
        ("m0_loro", "Mode 0 · attacker trained on Mode 0"),
        ("zero_shot", "Mode 1 · same attacker, not retrained"),
        ("aware", "Mode 1 · attacker retrained on Mode 1"),
    ]
    fig, ax = plt.subplots(figsize=(9, 4.6))
    width = 0.26
    x = np.arange(len(cfg.algos))
    for i, (key, text) in enumerate(bars):
        means = [report["results"][a][key]["mean"]["top1"] for a in cfg.algos]
        stds = [report["results"][a][key]["std"]["top1"] for a in cfg.algos]
        pos = x + (i - 1) * width
        ax.bar(
            pos,
            means,
            width * 0.92,
            yerr=stds,
            color=plots.SERIES[i],
            label=text,
            error_kw={"ecolor": plots.INK2, "elinewidth": 1, "capsize": 0},
        )
        for px, m in zip(pos, means, strict=True):
            ax.text(px, m + 0.03, f"{m:.2f}", ha="center", fontsize=8, color=plots.INK2)
    chance = report["chance_top1"]
    ax.axhline(chance, color=plots.INK2, linewidth=1, linestyle=(0, (4, 3)))
    ax.text(
        x[-1] + 0.45,
        chance + 0.015,
        f"chance 1/{len(report['classes'])}",
        ha="right",
        fontsize=8,
        color=plots.INK2,
    )
    ax.set_xticks(x, [ALGO_NAMES[a] for a in cfg.algos])
    ax.set_ylim(0, 1.12)
    ax.set_ylabel("closed-world top-1 (mean ± std)")
    ax.grid(axis="y", color=plots.GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.legend(frameon=False, fontsize=8, loc="upper center", ncol=3, bbox_to_anchor=(0.5, 1.0))
    plots._style(ax)
    tag = report["provenance"]["data_selector"]["mode_tag"]
    fig.suptitle(
        f"Exp 2 · naive padding vs a retrained attacker\n{len(report['classes'])} sites · "
        f"{tag} · std over LORO folds (Mode 1 rounds for the not-retrained attacker)",
        color=plots.INK,
        fontsize=11,
        x=0.01,
        ha="left",
    )
    fig.tight_layout()
    plots._badge(fig, report["provenance"]["label"])
    return plots._save(fig, out_dir / "accuracy_drop_rebound.png")


def _importance_shift(report: dict[str, Any], cfg: Exp2Config, out_dir: Path) -> str:
    import matplotlib.pyplot as plt

    # No shared y axis: each panel gets its own tick labels, in the same fixed group order (a
    # shared axis let the last panel's labels overwrite the first's).
    fig, axes = plt.subplots(1, len(cfg.algos), figsize=(5.2 * len(cfg.algos), 4.2))
    axes = np.atleast_1d(axes)
    groups = list(tabular.GROUPS)
    for ax, algo in zip(axes, cfg.algos, strict=True):
        g = report["importance_groups"][algo]
        order = groups  # tabular.GROUPS order, identical in every panel
        y = np.arange(len(order))[::-1]
        for i, (stage, text) in enumerate(
            (("m0", "trained on Mode 0"), ("m1", "trained on Mode 1"))
        ):
            vals = [g[stage].get(k, 0.0) for k in order]
            ax.barh(
                y + (0.2 if i == 0 else -0.2), vals, 0.38, color=plots.SERIES[i * 2], label=text
            )
        ax.set_yticks(y, order, fontsize=9)
        ax.set_xlabel("share of total importance")
        ax.set_title(ALGO_NAMES[algo], color=plots.INK2, fontsize=9, loc="left")
        ax.grid(axis="x", color=plots.GRID, linewidth=0.8)
        ax.set_axisbelow(True)
        plots._style(ax)
    axes[0].legend(frameon=False, fontsize=8, loc="lower right")
    fig.suptitle(
        "Exp 2 · where the signal is: feature-group importance, Mode 0 vs Mode 1 attackers\n"
        "all-feature models of the LORO folds; groups with more features get larger shares",
        color=plots.INK,
        fontsize=11,
        x=0.01,
        ha="left",
    )
    fig.tight_layout()
    plots._badge(fig, report["provenance"]["label"])
    return plots._save(fig, out_dir / "importance_shift.png")
