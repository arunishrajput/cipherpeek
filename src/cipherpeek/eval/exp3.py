"""Exp 3, LIVE (task 9.6, EXPERIMENTS "Exp 3"): Mode 2 at the chosen operating points against a
defense-aware attacker, on traces collected through the live tunnel (`m2-<cfg>`).

Per operating point (closed world, monitored sites):
- **Attack:** RF and XGB, nested leave-one-round-out on the point's live traces (Exp 2's tuned
  procedure via `exp3_sim._loro`); the stronger (higher mean top-1) is the point's attacker.
  Overall top-1, set-level accuracy and within-set accuracy vs chance 1/K (EXPERIMENTS §3.3).
- **Overhead vs m0** (EXPERIMENTS §3.4): per site the relative change of the median trace bytes
  (BO, total / up / down), packets, Navigation Timing page load and trace duration. The datasets
  come from different sessions, so this TO mixes drift in; the fair TO is the interleaved run.
- **What Mode 2 did live**, from each visit's index line (operator-side): forced and tail cell
  shares, loads routed to their own set, cap hits, the max hold at either end and the mean hold
  per held frame.
- **Sim vs live:** the same point's SIMULATED numbers from `results/exp3_sim/pareto.json` (by
  name) and the gap live − simulated.

**Interleaved TO** (task 9.5b): per site, the median page load of each mode in the `overhead`
session relative to Mode 0 in the same session → `overhead_interleaved.json`.

Secondary points have fewer rounds ("reduced", 3 × 4): their LORO has 3 folds. A point whose
dataset is not collected yet is reported as missing, never estimated.
"""

import re
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np

from cipherpeek.common import index
from cipherpeek.common.config import load_yaml
from cipherpeek.common.index import IndexRecord
from cipherpeek.common.paths import data_dir, resolve, results_dir
from cipherpeek.common.provenance import git_sha, utc_now, write_json
from cipherpeek.eval import plots
from cipherpeek.eval.config import Exp3Config
from cipherpeek.eval.exp1 import _importance
from cipherpeek.eval.exp3_sim import _set_scores
from cipherpeek.eval.harness import mean_std, provenance, rel
from cipherpeek.features import tabular
from cipherpeek.models import cv, metrics
from cipherpeek.models.config import ModelsConfig
from cipherpeek.models.dataset import load, select_records
from cipherpeek.models.search import Problem, nested_cv

LIVE = "LIVE"
QUESTION = (
    "Does Mode 2 morphing hold against an attacker who retrains on morphed traffic, and at what "
    "cost? (LIVE, at the operating points chosen in simulation)"
)
TEMPLATE_SET = re.compile(r"s(\d+)p\d+")
OVERHEAD_KIND = "overhead"


def _med(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


def _rel(new: float | None, old: float | None) -> float | None:
    return None if new is None or old is None or old <= 0 else (new - old) / old


def _per_site(recs: list[IndexRecord]) -> dict[str, dict[str, float | None]]:
    by: dict[str, list[IndexRecord]] = defaultdict(list)
    for r in recs:
        by[r.site_id].append(r)
    return {
        s: {
            "n": len(rs),
            "bytes_total": _med([float(r.bytes_out + r.bytes_in) for r in rs]),
            "bytes_up": _med([float(r.bytes_out) for r in rs]),
            "bytes_down": _med([float(r.bytes_in) for r in rs]),
            "packets": _med([float(r.n_packets) for r in rs]),
            "page_load_ms": _med([r.page_load_ms for r in rs if r.page_load_ms is not None]),
            "duration_s": _med([r.duration_s for r in rs if r.duration_s is not None]),
        }
        for s, rs in sorted(by.items())
    }


def _summary(rows: dict[str, dict[str, Any]], keys: tuple[str, ...]) -> dict[str, Any]:
    out = {}
    for k in keys:
        vals = [v[k] for v in rows.values() if v.get(k) is not None]
        out[k] = {
            "mean_over_sites": float(np.mean(vals)) if vals else None,
            "median_over_sites": float(np.median(vals)) if vals else None,
            "n_sites": len(vals),
        }
    return out


def overhead_vs_m0(m2: list[IndexRecord], m0: list[IndexRecord]) -> dict[str, Any]:
    """Per site, the relative change of the medians, Mode 2 vs Mode 0 (EXPERIMENTS §3.4)."""
    a, b = _per_site(m0), _per_site(m2)
    rows = {}
    for s in sorted(set(a) & set(b)):
        rows[s] = {
            "n": {"m0": a[s]["n"], "m2": b[s]["n"]},
            "bo_total": _rel(b[s]["bytes_total"], a[s]["bytes_total"]),
            "bo_up": _rel(b[s]["bytes_up"], a[s]["bytes_up"]),
            "bo_down": _rel(b[s]["bytes_down"], a[s]["bytes_down"]),
            "packets_change": _rel(b[s]["packets"], a[s]["packets"]),
            "to_page_load": _rel(b[s]["page_load_ms"], a[s]["page_load_ms"]),
            "to_wire": _rel(b[s]["duration_s"], a[s]["duration_s"]),
            "medians": {"m0": a[s], "m2": b[s]},
        }
    keys = ("bo_total", "bo_up", "bo_down", "packets_change", "to_page_load", "to_wire")
    return {"sites": rows, "summary": _summary(rows, keys)}


def mode2_live(recs: list[IndexRecord], set_of_site: dict[str, int]) -> dict[str, Any]:
    """What the tunnel did on these visits (from each line's `mode2` view, both ends)."""
    cells = defaultdict(int)
    own, routed, max_hold = 0, 0, 0.0
    for r in recs:
        m = r.mode2 or {}
        for end in ("client", "exit"):
            view = m.get(end) or {}
            for kind, n in (view.get("cells") or {}).items():
                cells[kind] += int(n)
            max_hold = max(max_hold, float(view.get("max_delay_ms") or 0.0))
        tmpl = (m.get("client") or {}).get("template") or ""
        if (hit := TEMPLATE_SET.fullmatch(tmpl)) is not None:
            routed += 1
            own += int(int(hit[1]) == set_of_site.get(r.site_id, -1))
    total = sum(cells.values())
    delay = sum(r.shaping_delay_ms or 0.0 for r in recs)
    held = sum(r.shaping_held_frames or 0 for r in recs)
    return {
        "n_visits": len(recs),
        "visits_with_mode2_view": sum(1 for r in recs if r.mode2),
        "cells": dict(cells),
        "forced_cell_share": cells["forced"] / total if total else None,
        "tail_cell_share": cells["tail"] / total if total else None,
        "routed_to_own_set": own / routed if routed else None,
        "cap_hit_share": float(np.mean([r.cap_hit for r in recs])) if recs else None,
        "max_hold_ms": max_hold,
        "mean_hold_ms_per_frame": delay / held if held else None,
    }


def _attack(
    X: np.ndarray,
    labels: np.ndarray,
    rounds: np.ndarray,
    classes: tuple[str, ...],
    algo: str,
    mcfg: ModelsConfig,
    set_of_class: np.ndarray,
) -> dict[str, Any]:
    """Nested LORO (inner LORO: search only), the same procedure and scores as the SIMULATED
    sweep (`exp3_sim._loro`), plus what explains them: per-site top-1 / within-set accuracy and
    the confusion matrix from the pooled out-of-fold predictions, and feature-group importance."""
    p = Problem(X, np.searchsorted(classes, labels), classes, "closed")
    outer = cv.loro_folds(rounds, labels)
    res = nested_cv(p, outer, lambda o: cv.loro_folds(rounds, labels, subset=o.train), algo, mcfg)
    folds, pooled = [], np.zeros((len(labels), len(classes)))
    for o in res:
        pooled[o.test] = o.proba
        scores = _set_scores(p.y[o.test], o.proba, set_of_class)
        folds.append({"fold": o.name, "n_test": len(o.test), **scores})
    keys = [k for k in folds[0] if k not in ("fold", "n_test")]
    per_site = {}
    for i, c in enumerate(classes):
        rows = p.y == i
        per_site[c] = {"n": int(rows.sum()), **_set_scores(p.y[rows], pooled[rows], set_of_class)}
    names = list(tabular.feature_names())
    imp = _importance(names, np.vstack([o.importances for o in res]), algo)
    return {
        "folds": folds,
        **mean_std([{k: f[k] for k in keys} for f in folds]),
        "pooled": _set_scores(p.y, pooled, set_of_class),
        "per_site": per_site,
        "confusion": metrics.confusion(p.y, pooled, len(classes)).tolist(),
        "importance_groups": imp["groups"],
        "best_params": [o.search.best_params for o in res],
    }


def _sim_point(pareto: dict[str, Any], name: str) -> dict[str, Any] | None:
    for p in pareto.get("points", []):
        if p.get("name") == name:
            return {
                "config_id": p.get("config_id"),
                "attacker": p["strongest"],
                **p["privacy"],
                "privacy_std": p["privacy_std"],
                "bo_total": p["overhead"]["bo_total"],
                "to_sim": p["overhead"]["to_sim"],
                "forced_cell_share": p["overhead"]["forced_cell_share"],
                "tail_cell_share": p["overhead"]["tail_cell_share"],
            }
    return None


def run_point(
    name: str,
    point: dict[str, Any],
    sel,
    baseline_recs: list[IndexRecord],
    algos: tuple[str, ...],
    mcfg: ModelsConfig,
    pareto: dict[str, Any],
    data: Path,
    reduced: bool,
) -> dict[str, Any]:
    d = load(sel.selector(), data=data)
    labels = d.labels(open_world=False)
    classes = tuple(sorted(set(labels.tolist())))
    set_of_site = {s: i for i, members in enumerate(point["sets"]) for s in members}
    missing = [c for c in classes if c not in set_of_site]
    if missing:
        raise ValueError(f"{name}: sites {missing} are in no set of the point")
    set_of_class = np.array([set_of_site[c] for c in classes])
    attack = {a: _attack(d.X, labels, d.rounds, classes, a, mcfg, set_of_class) for a in algos}
    strongest = max(algos, key=lambda a: attack[a]["mean"]["top1"])
    recs = select_records(data, sel.selector())
    over = overhead_vs_m0(recs, baseline_recs)
    live = {
        "top1": attack[strongest]["mean"]["top1"],
        "set_level": attack[strongest]["mean"]["set_level"],
        "within_set": attack[strongest]["mean"]["within_set"],
        "bo_total": over["summary"]["bo_total"]["mean_over_sites"],
    }
    sim = _sim_point(pareto, name)
    return {
        "provenance": provenance("exp3", d, mcfg),
        "label": f"{LIVE} (reduced: {len(set(d.rounds.tolist()))} rounds)" if reduced else LIVE,
        "mode_tag": sel.mode_tag,
        "K": point["K"],
        "P": point["P"],
        "delay_ms": point["delay_ms"],
        "quantile": point["quantile"],
        "sets": point["sets"],
        "rounds": sorted(set(d.rounds.tolist())),
        "n_traces": len(d),
        "chance_within_set": 1 / point["K"],
        "chance_top1": 1 / len(classes),
        "attack": attack,
        "strongest": strongest,
        "privacy": {k: attack[strongest]["mean"][k] for k in ("top1", "set_level", "within_set")},
        "privacy_std": {
            k: attack[strongest]["std"][k] for k in ("top1", "set_level", "within_set")
        },
        "overhead_vs_m0": over,
        "mode2_live": mode2_live(recs, set_of_site),
        "mode2_live_per_site": {
            c: mode2_live([r for r in recs if r.site_id == c], set_of_site) for c in classes
        },
        "simulated": sim,
        "sim_vs_live_gap": None
        if sim is None
        else {k: live[k] - sim[k] for k in ("top1", "set_level", "within_set", "bo_total")}
        | {"definition": "live − simulated (same point, same metric definitions)"},
    }


def interleaved(data: Path, env: str, modes: tuple[str, ...]) -> dict[str, Any] | None:
    """TO from the interleaved overhead session: each mode vs Mode 0 of the same session."""
    recs = [
        r
        for r in index.read(index.index_path(data))
        if r.kind == OVERHEAD_KIND and r.env == env and r.status == "ok"
    ]
    by_mode = {m: [r for r in recs if r.mode_tag == f"overhead-{m}"] for m in modes}
    if not recs or not by_mode.get("m0"):
        return None
    base = _per_site(by_mode["m0"])
    out: dict[str, Any] = {}
    for m, rs in by_mode.items():
        if m == "m0" or not rs:
            continue
        cur = _per_site(rs)
        rows = {
            s: {
                "n": {"m0": base[s]["n"], m: cur[s]["n"]},
                "to_page_load": _rel(cur[s]["page_load_ms"], base[s]["page_load_ms"]),
                "to_wire": _rel(cur[s]["duration_s"], base[s]["duration_s"]),
                "bo_total": _rel(cur[s]["bytes_total"], base[s]["bytes_total"]),
                "medians": {"m0": base[s], m: cur[s]},
            }
            for s in sorted(set(base) & set(cur))
        }
        out[m] = {"sites": rows, "summary": _summary(rows, ("to_page_load", "to_wire", "bo_total"))}
    times = sorted(r.collected_at for r in recs)
    return {
        "provenance": {
            "experiment": "exp3-overhead-interleaved",
            "label": LIVE,
            "created_at": utc_now(),
            "git_sha": git_sha(),
            "data_selector": {"env": env, "kind": OVERHEAD_KIND, "mode_tags": list(modes)},
            "data_hash": index.data_hash(data, recs),
            "n_traces": {m: len(rs) for m, rs in by_mode.items()},
            "collected": {"first": times[0], "last": times[-1]},
        },
        "what": "per site, the relative change of the median over OK visits of each mode vs Mode 0 "
        "in the same interleaved session (EXPERIMENTS §3.4): to_page_load from Navigation Timing, "
        "to_wire from the trace duration, bo_total from the trace bytes",
        "modes": out,
    }


def run(
    cfg: Exp3Config, mcfg: ModelsConfig, out_dir: Path | None = None, data: Path | None = None
) -> dict[str, Any]:
    out_dir = out_dir or results_dir() / "exp3"
    data = data or data_dir()
    points_doc = load_yaml(cfg.points_file)
    pareto_path = resolve(cfg.sim)
    import json

    pareto = json.loads(pareto_path.read_text(encoding="utf-8"))
    baseline = select_records(data, cfg.baseline.selector())
    results: dict[str, Any] = {}
    missing: dict[str, str] = {}
    for name, sel in cfg.points.items():
        try:
            recs = select_records(data, sel.selector())
        except ValueError as exc:
            missing[name] = str(exc)
            continue
        rounds = sorted({r.round_id for r in recs})
        sites_per_round = {rid: {r.site_id for r in recs if r.round_id == rid} for rid in rounds}
        all_sites = {r.site_id for r in recs}
        if len(rounds) < 2 or any(v != all_sites for v in sites_per_round.values()):
            missing[name] = f"incomplete: rounds {rounds}, not every site in every round"
            continue
        reduced = name != points_doc["primary"]
        results[name] = run_point(
            name, points_doc["points"][name], sel, baseline, cfg.algos, mcfg, pareto, data, reduced
        )
    if not results:
        raise ValueError(f"no Mode 2 point has live traces yet: {missing}")
    inter = interleaved(data, cfg.overhead.env, cfg.overhead.modes)
    files = []
    if inter is not None:
        write_json(out_dir / "overhead_interleaved.json", inter)
        files.append(rel(out_dir / "overhead_interleaved.json"))
    report: dict[str, Any] = {
        "provenance": {
            "experiment": "exp3",
            "label": LIVE,
            "created_at": utc_now(),
            "git_sha": git_sha(),
            "points": {n: r["provenance"] for n, r in results.items()},
            "baseline_selector": cfg.baseline.selector().as_dict(),
            "baseline_data_hash": index.data_hash(data, baseline),
            "simulated_reference": rel(pareto_path),
            "seeds": mcfg.seeds.model_dump(),
        },
        "question": QUESTION,
        "primary": points_doc["primary"],
        "cv": "nested leave-one-round-out on each point's live traces (inner LORO: search only); "
        "the stronger of the algorithms (higher mean top-1) is the point's attacker",
        "std": "sample standard deviation over outer folds, ddof=1",
        "metrics": "top1 = overall 12-way top-1; set_level = P(predicted site in the true site's "
        "anonymity set); within_set = argmax restricted to the true set's sites, vs chance 1/K "
        "(EXPERIMENTS §3.3); bo_total = mean over sites of the per-site relative change of the "
        "median trace bytes vs m0",
        "caveat_to": "overhead_vs_m0 compares datasets from different sessions (drift); the fair "
        "TO is overhead_interleaved",
        "points": results,
        "missing": missing,
        "overhead_interleaved": None
        if inter is None
        else {m: v["summary"] for m, v in inter["modes"].items()},
    }
    figs = [_pareto_figure(report, pareto, out_dir), _within_figure(report, out_dir)]
    for name, r in results.items():
        a = r["attack"][r["strongest"]]
        classes = list(a["per_site"])
        path = plots.confusion(
            np.array(a["confusion"]),
            classes,
            f"Exp 3 ({r['label']}) · {name} · retrained attacker ({r['strongest'].upper()})",
            f"pooled out-of-fold predictions, nested LORO · {len(r['sets'])} sets of K={r['K']}"
            " (results/exp3/metrics.json → sets)",
            LIVE,
            out_dir / f"confusion_{name}.png",
        )
        figs.append(rel(Path(path)))
    report["figures"] = figs
    report["files"] = files
    write_json(out_dir / "metrics.json", report)
    return report


# --- figures -------------------------------------------------------------------------------------


def _references() -> list[tuple[str, float, float]]:
    """LIVE Mode 0 / Mode 1 reference points (top-1, BO) from Exp 1 / Exp 2, when present."""
    import json

    out = []
    exp2 = results_dir() / "exp2" / "metrics.json"
    over = results_dir() / "exp2" / "overhead_m1.json"
    if exp2.exists() and over.exists():
        doc = json.loads(exp2.read_text(encoding="utf-8"))
        bo = json.loads(over.read_text(encoding="utf-8"))["summary"]["bo_total"]["mean_over_sites"]
        res = doc["results"]
        m0 = max(r["m0_loro"]["mean"]["top1"] for r in res.values())
        m1 = max(r["aware"]["mean"]["top1"] for r in res.values())
        out = [("Mode 0 (LIVE, Exp 2)", 0.0, m0), ("Mode 1 aware (LIVE, Exp 2)", bo, m1)]
    return out


def _pareto_figure(report: dict[str, Any], pareto: dict[str, Any], out_dir: Path) -> str:
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(9, 5.6))
    grid = [p for p in pareto.get("points", []) if p.get("on_grid")]
    ax.scatter(
        [p["overhead"]["bo_total"] for p in grid],
        [p["privacy"]["top1"] for p in grid],
        s=14,
        color=plots.AXIS,
        edgecolors="none",
        label="SIMULATED sweep points",
    )
    by = {p["name"]: p for p in grid}
    front = [by[n] for n in pareto.get("front", []) if n in by]
    ax.plot(
        [p["overhead"]["bo_total"] for p in front],
        [p["privacy"]["top1"] for p in front],
        color=plots.INK2,
        linewidth=1,
        label="SIMULATED Pareto front",
    )
    for i, (name, r) in enumerate(report["points"].items()):
        color = plots.SERIES[i % len(plots.SERIES)]
        live = (r["overhead_vs_m0"]["summary"]["bo_total"]["mean_over_sites"], r["privacy"]["top1"])
        ax.scatter(*live, s=70, color=color, zorder=3, label=f"{name} ({r['label']})")
        if r["simulated"] is not None:
            sim = (r["simulated"]["bo_total"], r["simulated"]["top1"])
            ax.scatter(*sim, s=70, facecolors="none", edgecolors=color, linewidths=1.5, zorder=3)
            ax.annotate("", xy=live, xytext=sim, arrowprops={"arrowstyle": "->", "color": color})
    for j, (label, bo, top1) in enumerate(_references()):
        ax.scatter(bo, top1, s=50, marker="D", color=plots.INK, zorder=3)
        ax.annotate(
            label,
            (bo, top1),
            fontsize=7,
            color=plots.INK,
            xytext=(10, 4 - 12 * j),
            textcoords="offset points",
        )
    ax.axhline(1 / 12, color=plots.INK2, linewidth=1, linestyle=(0, (4, 3)))
    ax.annotate(
        "chance (1/12)",
        (ax.get_xlim()[1], 1 / 12),
        fontsize=7,
        color=plots.INK2,
        ha="right",
        va="bottom",
    )
    ax.set_xlabel("bandwidth overhead (mean over sites of the per-site median change vs m0)")
    ax.set_ylabel("overall top-1 of the retrained attacker (12 sites)")
    ax.set_ylim(0, 1.05)
    ax.grid(color=plots.GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    plots._style(ax)
    ax.legend(frameon=False, fontsize=7, loc="upper right")
    ax.set_title(
        "hollow = the same point SIMULATED, arrow = SIMULATED → LIVE",
        color=plots.INK2,
        fontsize=9,
        loc="left",
    )
    fig.suptitle(
        "Exp 3 · Mode 2 operating points, LIVE vs SIMULATED",
        color=plots.INK,
        fontsize=11,
        x=0.01,
        ha="left",
    )
    fig.tight_layout()
    plots._badge(fig, "LIVE vs SIMULATED")
    return rel(Path(plots._save(fig, out_dir / "pareto_live_vs_sim.png")))


def _within_figure(report: dict[str, Any], out_dir: Path) -> str:
    import matplotlib.pyplot as plt

    names = list(report["points"])
    fig, ax = plt.subplots(figsize=(8, 4.6))
    x = np.arange(len(names))
    w = 0.36
    within = [report["points"][n]["privacy"]["within_set"] for n in names]
    within_sd = [report["points"][n]["privacy_std"]["within_set"] for n in names]
    level = [report["points"][n]["privacy"]["set_level"] for n in names]
    ax.bar(
        x - w / 2,
        within,
        w,
        yerr=within_sd,
        color=plots.SERIES[0],
        label="within-set accuracy",
        error_kw={"ecolor": plots.INK2, "capsize": 3},
    )
    ax.bar(x + w / 2, level, w, color=plots.SERIES[1], label="set-level accuracy")
    for i, n in enumerate(names):
        k = report["points"][n]["K"]
        ax.hlines(1 / k, i - w, i, colors=plots.INK, linestyles=(0, (3, 2)), linewidth=1.5)
        ax.annotate(
            f"1/K = {1 / k:.3f}",
            (i - w, 1 / k),
            fontsize=7,
            color=plots.INK,
            xytext=(0, 3),
            textcoords="offset points",
        )
    ax.set_xticks(x, [f"{n}\n{report['points'][n]['label']}" for n in names], fontsize=8)
    ax.set_ylim(0, 1.1)
    ax.set_ylabel("retrained attacker's accuracy\n(mean over LORO folds)")
    ax.grid(axis="y", color=plots.GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    plots._style(ax)
    ax.legend(frameon=False, fontsize=8, loc="upper right")
    fig.suptitle(
        "Exp 3 (LIVE) · within-set accuracy vs chance 1/K, and set-level leakage",
        color=plots.INK,
        fontsize=11,
        x=0.01,
        ha="left",
    )
    fig.tight_layout()
    plots._badge(fig, LIVE)
    return rel(Path(plots._save(fig, out_dir / "within_set_vs_chance.png")))
