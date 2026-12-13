"""Exp 3, SIMULATED (Phase 8): anonymity sets, simulator validity and the Mode 2 sweep
(tasks 8.3, 8.8–8.10, EXPERIMENTS Exp 3 + §4, ADR-007, ADR-008). Every output is labelled SIMULATED.

- `sets_report`: the anonymity sets for each K (`artifacts/mode2/sets_K<k>.json` and
  `results/exp3_sim/sets.json`), with each set's padding cost, the `group_hint` grouping's cost
  for comparison, and whether leave-one-round-out data picks the same partition.
- `sim_validity`: Mode 1 simulated on the m0 traces vs **live** Mode 1 (Exp 2's dataset), with the
  same attackers. It quantifies the sim-vs-live gap before the Mode 2 simulation is trusted →
  `results/exp3_sim/sim_validity.json`.
- `sweep`: for each configuration (K × P × delay budget, plus ablations), every m0 trace is shaped
  with a book built **without its own round**. The attacker is retrained on the simulated traces
  (nested LORO, RF and XGB, the stronger reported). Results: overall top-1, set-level accuracy,
  within-set accuracy vs 1/K, BO, simulated TO → `results/exp3_sim/pareto.{json,png}`. Then the
  operating-point rule → `configs/mode2_points.yaml`.
"""

import json
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np
import yaml

from cipherpeek.common import index
from cipherpeek.common.config import load_yaml
from cipherpeek.common.paths import artifacts_dir, configs_dir, data_dir, results_dir
from cipherpeek.common.provenance import git_sha, utc_now, write_json
from cipherpeek.common.tracestore import read_trace
from cipherpeek.eval import plots
from cipherpeek.eval.config import Exp3SimConfig, SimValidityConfig
from cipherpeek.eval.harness import mean_std, rel
from cipherpeek.eval.simulate import (
    APPROXIMATIONS,
    SIMULATED,
    nonce_for,
    simulate_mode1,
    simulate_mode2,
)
from cipherpeek.features import tabular
from cipherpeek.models import cv, metrics
from cipherpeek.models.config import ModelsConfig
from cipherpeek.models.dataset import load as load_dataset
from cipherpeek.models.dataset import select_records
from cipherpeek.models.search import Problem, fit, nested_cv, search_many
from cipherpeek.models.train import library_versions
from cipherpeek.morph.build import (
    MODE2_ALGO,
    TraceRec,
    build_book,
    config_id,
    load_traces,
)
from cipherpeek.morph.bursts import trace_demand
from cipherpeek.morph.config import Mode2Design, Mode2Params, make_params
from cipherpeek.morph.sets import best_partition, partition_cost, relative_padding_cost
from cipherpeek.tunnel.config import load_tunnel_config
from cipherpeek.tunnel.policies import config_id as policy_config_id
from cipherpeek.tunnel.policies.mode1 import Mode1NaivePadding

SIM_VERSION = 1  # bump on any simulator or evaluation change (part of the sweep cache key)
OUT_DIR = "exp3_sim"


def _prov(experiment: str, selector: dict, data_hash: Any, mcfg: ModelsConfig | None) -> dict:
    return {
        "experiment": experiment,
        "label": SIMULATED,
        "created_at": utc_now(),
        "git_sha": git_sha(),
        "data_selector": selector,
        "data_hash": data_hash,
        "versions": {
            "feature": tabular.FEATURE_VERSION,
            "simulator": SIM_VERSION,
            "mode2_algo": MODE2_ALGO,
            **library_versions(),
        },
        "seeds": mcfg.seeds.model_dump() if mcfg else {},
    }


# --- attacker helpers ----------------------------------------------------------------------------


def _features(traces: list[np.ndarray]) -> np.ndarray:
    return np.vstack([tabular.extract(t) for t in traces])


def _problem(X: np.ndarray, labels: np.ndarray, classes: tuple[str, ...]) -> Problem:
    return Problem(X, np.searchsorted(classes, labels), classes, "closed")


def _set_scores(y: np.ndarray, proba: np.ndarray, set_of_class: np.ndarray) -> dict[str, float]:
    """Overall top-1/top-3, set-level accuracy (predicted site in the true site's set) and
    within-set accuracy (the argmax restricted to the true set's sites) (EXPERIMENTS §3.3)."""
    pred = proba.argmax(axis=1)
    same = set_of_class[None, :] == set_of_class[y][:, None]
    within = np.where(same, proba, -np.inf).argmax(axis=1)
    return {
        "top1": metrics.top_k(y, proba, 1),
        "top3": metrics.top_k(y, proba, 3),
        "set_level": float(np.mean(set_of_class[pred] == set_of_class[y])),
        "within_set": float(np.mean(within == y)),
    }


def _loro(
    X: np.ndarray,
    labels: np.ndarray,
    rounds: np.ndarray,
    classes: tuple[str, ...],
    algo: str,
    mcfg: ModelsConfig,
    set_of_class: np.ndarray | None = None,
) -> dict[str, Any]:
    """Nested leave-one-round-out (inner LORO search), per-fold and pooled scores."""
    p = _problem(X, labels, classes)
    outer = cv.loro_folds(rounds, labels)
    res = nested_cv(p, outer, lambda o: cv.loro_folds(rounds, labels, subset=o.train), algo, mcfg)
    sets = set_of_class if set_of_class is not None else np.arange(len(classes))
    folds, pooled = [], np.zeros((len(labels), len(classes)))
    for o in res:
        pooled[o.test] = o.proba
        folds.append(
            {"fold": o.name, "n_test": len(o.test), **_set_scores(p.y[o.test], o.proba, sets)}
        )
    keys = [k for k in folds[0] if k not in ("fold", "n_test")]
    return {
        "folds": folds,
        **mean_std([{k: f[k] for k in keys} for f in folds]),
        "pooled": _set_scores(p.y, pooled, sets),
        "best_params": [o.search.best_params for o in res],
    }


def _train_all_predict(
    Xa: np.ndarray, la: np.ndarray, ra: np.ndarray, Xb: np.ndarray, classes, algo, mcfg
) -> np.ndarray:
    """Search on A's LORO folds, refit on all of A, predict B (the zero-shot / transfer setup)."""
    p = _problem(Xa, la, classes)
    search = search_many(p, {"a": cv.loro_folds(ra, la)}, algo, mcfg)["a"]
    model = fit(p, np.arange(len(la)), algo, mcfg, search.best_params)
    return np.asarray(model.predict_proba(Xb), dtype=np.float64)


def _transfer(y: np.ndarray, rounds: np.ndarray, proba: np.ndarray, n: int) -> dict[str, Any]:
    per = [
        {"round": r, **metrics.closed_world(y[rounds == r], proba[rounds == r], n)}
        for r in sorted(set(rounds.tolist()))
    ]
    return {
        "rounds": per,
        **mean_std([{k: x[k] for k in ("top1", "top3", "macro_f1")} for x in per]),
        "pooled": metrics.closed_world(y, proba, n),
    }


# --- sets (task 8.3) -----------------------------------------------------------------------------


def _site_costs(recs: list[TraceRec], design: Mode2Design):
    slot_s = design.slot_ms / 1000
    d = design.sets.delay_ms // design.slot_ms
    dem: dict[str, list[np.ndarray]] = defaultdict(list)
    real: dict[str, list[int]] = defaultdict(list)
    for r in recs:
        dem[r.site].append(trace_demand(r.trace, slot_s, d, design.cell_wire))
        real[r.site].append(int(r.trace["length"].sum()))
    return relative_padding_cost(dem, real, design.sets.quantile, design.cell_wire)


def _group_hint() -> dict[str, str]:
    sites = load_yaml("sites").get("sites", [])
    return {s["id"]: s.get("group_hint") for s in sites if s.get("kind") == "monitored"}


def partition_for(recs: list[TraceRec], design: Mode2Design, k: int) -> list[tuple[str, ...]]:
    sites = sorted({r.site for r in recs})
    return best_partition(sites, k, _site_costs(recs, design))[0]


def sets_report(
    design: Mode2Design, ks: tuple[int, ...], selector, data: Path | None = None
) -> dict[str, Any]:
    data = data or data_dir()
    recs, dhash = load_traces(data, selector)
    sites = sorted({r.site for r in recs})
    rounds = sorted({r.round_id for r in recs})
    cost = _site_costs(recs, design)
    hint = _group_hint()
    hint_groups: dict[str, list[str]] = defaultdict(list)
    for s in sites:
        hint_groups[str(hint.get(s))].append(s)
    out: dict[str, Any] = {}
    for k in ks:
        part, mean = best_partition(sites, k, cost)
        loo = {}
        for r in rounds:
            rest = [x for x in recs if x.round_id != r]
            loo[r] = best_partition(sites, k, _site_costs(rest, design))[0] == part
        doc = {
            "K": k,
            "sets": [list(s) for s in part],
            "set_costs": {f"s{i}": cost(s) / len(s) for i, s in enumerate(part)},
            "mean_relative_padding": mean,
            "stable_leave_one_round_out": loo,
            "stable": all(loo.values()),
        }
        groups = list(hint_groups.values())
        if all(len(g) == k for g in groups):
            doc["group_hint"] = {
                "sets": [sorted(g) for g in groups],
                "mean_relative_padding": partition_cost(groups, cost),
            }
        out[f"K{k}"] = doc
        prov = _prov("mode2-sets", selector.as_dict(), dhash, None)
        write_json(artifacts_dir() / "mode2" / f"sets_K{k}.json", {"provenance": prov, **doc})
    report = {
        "provenance": _prov("mode2-sets", selector.as_dict(), dhash, None),
        "what": "anonymity sets of the monitored sites for each K: the exhaustive minimum over "
        "partitions into equal sets of the mean relative padding of each set's single template "
        "(per-slot quantile of every member trace's demand at sets.delay_ms), computed on all m0 "
        "rounds; `stable` = leave-one-round-out data picks the same partition",
        "design": {
            "slot_ms": design.slot_ms,
            "sets_delay_ms": design.sets.delay_ms,
            "sets_quantile": design.sets.quantile,
        },
        "by_K": out,
    }
    write_json(results_dir() / OUT_DIR / "sets.json", report)
    return report


# --- simulator validity (task 8.8) ---------------------------------------------------------------


def _site_medians(sites: np.ndarray, traces: list[np.ndarray]) -> dict[str, dict[str, float]]:
    by: dict[str, list[np.ndarray]] = defaultdict(list)
    for s, t in zip(sites.tolist(), traces, strict=True):
        by[s].append(t)
    out = {}
    for s, ts in sorted(by.items()):
        up = [float(t["length"][t["direction"] == 1].sum()) for t in ts]
        down = [float(t["length"][t["direction"] == -1].sum()) for t in ts]
        out[s] = {
            "bytes_up": statistics.median(up),
            "bytes_down": statistics.median(down),
            "bytes_total": statistics.median([a + b for a, b in zip(up, down, strict=True)]),
            "packets": statistics.median([float(len(t)) for t in ts]),
        }
    return out


def _bo(new: dict, old: dict) -> dict[str, Any]:
    keys = ("bytes_total", "bytes_up", "bytes_down", "packets")
    per = {
        s: {k: (new[s][k] - old[s][k]) / old[s][k] for k in keys if old[s][k] > 0}
        for s in sorted(set(new) & set(old))
    }
    summary = {
        k: float(np.mean([v[k] for v in per.values() if k in v])) for k in keys
    }  # mean over sites
    return {"per_site": per, "mean_over_sites": summary}


def sim_validity(
    cfg: SimValidityConfig, mcfg: ModelsConfig, data: Path | None = None
) -> dict[str, Any]:
    data = data or data_dir()
    tcfg = load_tunnel_config()
    m1_id = policy_config_id(tcfg.shaping.mode1, Mode1NaivePadding.ALGO)
    if cfg.m1.mode_tag != f"m1-{m1_id}":
        raise ValueError(
            f"configs/tunnel.yaml Mode 1 is m1-{m1_id}, but the live data is {cfg.m1.mode_tag}: "
            "the simulator would not reproduce the live parameters"
        )
    recs, h0 = load_traces(data, cfg.m0.selector())
    d1 = load_dataset(cfg.m1.selector(), data=data)
    recs1 = select_records(data, cfg.m1.selector())
    live_traces = [read_trace(index.trace_file(data, r)) for r in recs1]
    sim = [
        simulate_mode1(
            r.trace,
            tcfg.shaping.mode1,
            np.random.default_rng([cfg.seed, int(nonce_for(r.trace_id, cfg.seed), 16)]),
            cfg.busy_ms,
        )
        for r in recs
    ]
    Xs = _features([s.trace for s in sim])
    X0 = load_dataset(cfg.m0.selector(), data=data).X
    sites0 = np.array([r.site for r in recs])
    rounds0 = np.array([r.round_id for r in recs])
    labels1, rounds1 = d1.labels(open_world=False), d1.rounds
    classes = tuple(sorted(set(sites0.tolist())))
    if tuple(sorted(set(labels1.tolist()))) != classes:
        raise ValueError("m0 and the live Mode 1 data must contain the same sites")
    y1 = np.searchsorted(classes, labels1)
    ys = np.searchsorted(classes, sites0)
    n = len(classes)
    attack: dict[str, Any] = {}
    for algo in cfg.algos:
        sim_aware = _loro(Xs, sites0, rounds0, classes, algo, mcfg)
        live_aware = _loro(d1.X, labels1, rounds1, classes, algo, mcfg)
        z_sim = _train_all_predict(X0, sites0, rounds0, Xs, classes, algo, mcfg)
        z_live = _train_all_predict(X0, sites0, rounds0, d1.X, classes, algo, mcfg)
        s2l = _train_all_predict(Xs, sites0, rounds0, d1.X, classes, algo, mcfg)
        l2s = _train_all_predict(d1.X, labels1, rounds1, Xs, classes, algo, mcfg)
        rows = {
            "aware_loro": {"sim": sim_aware, "live": live_aware},
            "zero_shot": {
                "sim": _transfer(ys, rounds0, z_sim, n),
                "live": _transfer(y1, rounds1, z_live, n),
            },
            "train_sim_test_live": _transfer(y1, rounds1, s2l, n),
            "train_live_test_sim": _transfer(ys, rounds0, l2s, n),
        }
        rows["gap_top1"] = {
            "aware_loro": sim_aware["mean"]["top1"] - live_aware["mean"]["top1"],
            "zero_shot": rows["zero_shot"]["sim"]["mean"]["top1"]
            - rows["zero_shot"]["live"]["mean"]["top1"],
        }
        attack[algo] = rows
    m0_med = _site_medians(sites0, [r.trace for r in recs])
    traffic = {
        "sim_vs_m0": _bo(_site_medians(sites0, [s.trace for s in sim]), m0_med),
        "live_vs_m0": _bo(_site_medians(labels1, live_traces), m0_med),
    }
    traffic["gap_mean_over_sites"] = {
        k: traffic["sim_vs_m0"]["mean_over_sites"][k] - traffic["live_vs_m0"]["mean_over_sites"][k]
        for k in traffic["sim_vs_m0"]["mean_over_sites"]
    }
    prov = _prov(
        "sim-validity",
        {"m0": cfg.m0.selector().as_dict(), "m1_live": cfg.m1.selector().as_dict()},
        {"m0": h0, "m1_live": d1.data_hash},
        mcfg,
    )
    prov["seeds"]["mode1_sim"] = cfg.seed
    report = {
        "provenance": prov,
        "label_note": "sim = Mode 1 SIMULATED on the m0 traces; live = the LIVE Mode 1 dataset "
        "(the same parameters, checked against configs/tunnel.yaml). Never mixed in one number.",
        "question": "How far is the simulator from the live tunnel, on the one defense we have "
        "measured live (Mode 1)?",
        "approximations": APPROXIMATIONS,
        "busy_ms": cfg.busy_ms,
        "attack": attack,
        "traffic": traffic,
        "what": "aware_loro = nested LORO on each dataset; zero_shot = trained on all m0, tested "
        "on each; train_sim_test_live / train_live_test_sim = trained on all of one, tested on "
        "all of the other (search on its LORO folds); traffic = per-site median change vs m0, "
        "mean over sites (trace bytes and packets as the observer records them)",
    }
    write_json(results_dir() / OUT_DIR / "sim_validity.json", report)
    return report


# --- the sweep (task 8.9) ------------------------------------------------------------------------


def _median(v: list[float]) -> float | None:
    return statistics.median(v) if v else None


def run_point(
    params: Mode2Params,
    recs: list[TraceRec],
    partition: list[tuple[str, ...]],
    algos: tuple[str, ...],
    mcfg: ModelsConfig,
) -> dict[str, Any]:
    """Simulate every trace with a book built without its round, then attack and measure."""
    set_of_site = {s: i for i, ss in enumerate(partition) for s in ss}
    rounds = sorted({r.round_id for r in recs})
    out_traces: list[np.ndarray] = []
    rows: list[dict[str, Any]] = []
    books = {}
    for rnd in rounds:
        book = build_book([r for r in recs if r.round_id != rnd], partition, params)
        books[rnd] = book.stats
        for r in recs:
            if r.round_id != rnd:
                continue
            res = simulate_mode2(
                r.trace, book, nonce_for(r.trace_id, params.seed), true_set=set_of_site[r.site]
            )
            out_traces.append(res.trace)
            up, down = res.runs
            last_cell = max(
                float(x.cell_slot[-1]) * params.slot_s
                + float(x.cell_index[-1]) * params.burst_gap_us / 1e6
                for x in res.runs
                if x.n_cells
            )
            rows.append(
                {
                    "site": r.site,
                    "round": r.round_id,
                    "real_up": up.real_bytes,
                    "real_down": down.real_bytes,
                    "wire_up": up.n_cells * params.cell_wire,
                    "wire_down": down.n_cells * params.cell_wire,
                    "cells": up.n_cells + down.n_cells,
                    "forced": res.stats["forced"]["up"] + res.stats["forced"]["down"],
                    "tail": res.stats["tail"]["up"] + res.stats["tail"]["down"],
                    "routed_ok": res.routed_set == set_of_site[r.site],
                    "max_delay_s": res.max_delay_s,
                    "to_sim": (res.last_delivery_s - res.last_real_s) / res.last_real_s
                    if res.last_real_s > 0
                    else None,
                    "to_wire": (last_cell - res.last_real_s) / res.last_real_s
                    if res.last_real_s > 0
                    else None,
                }
            )
    sites = np.array([r["site"] for r in rows])
    rnds = np.array([r["round"] for r in rows])
    classes = tuple(sorted(set(sites.tolist())))
    set_of_class = np.array([set_of_site[c] for c in classes])
    X = _features(out_traces)
    attack = {a: _loro(X, sites, rnds, classes, a, mcfg, set_of_class) for a in algos}
    strongest = max(algos, key=lambda a: attack[a]["mean"]["top1"])
    per_site: dict[str, dict[str, Any]] = {}
    for s in classes:
        rs = [r for r in rows if r["site"] == s]
        real = [r["real_up"] + r["real_down"] for r in rs]
        wire = [r["wire_up"] + r["wire_down"] for r in rs]
        per_site[s] = {
            "n": len(rs),
            "bo_total": (_median(wire) - _median(real)) / _median(real),
            "bo_up": (_median([r["wire_up"] for r in rs]) - _median([r["real_up"] for r in rs]))
            / max(1.0, _median([r["real_up"] for r in rs])),
            "bo_down": (
                _median([r["wire_down"] for r in rs]) - _median([r["real_down"] for r in rs])
            )
            / max(1.0, _median([r["real_down"] for r in rs])),
            "to_sim": _median([r["to_sim"] for r in rs if r["to_sim"] is not None]),
            "to_wire": _median([r["to_wire"] for r in rs if r["to_wire"] is not None]),
            "routed_to_own_set": float(np.mean([r["routed_ok"] for r in rs])),
            "traces_with_forced": float(np.mean([r["forced"] > 0 for r in rs])),
        }

    def over_sites(key: str) -> float:
        return float(np.mean([v[key] for v in per_site.values() if v[key] is not None]))

    cells = sum(r["cells"] for r in rows)
    summary = {
        "bo_total": over_sites("bo_total"),
        "bo_up": over_sites("bo_up"),
        "bo_down": over_sites("bo_down"),
        "to_sim": over_sites("to_sim"),
        "to_wire": over_sites("to_wire"),
        "routed_to_own_set": float(np.mean([r["routed_ok"] for r in rows])),
        "forced_cell_share": sum(r["forced"] for r in rows) / cells,
        "tail_cell_share": sum(r["tail"] for r in rows) / cells,
        "traces_with_forced": float(np.mean([r["forced"] > 0 for r in rows])),
        "max_delay_s": max(r["max_delay_s"] for r in rows),
    }
    return {
        "params": params.model_dump(mode="json"),
        "sets": [list(s) for s in partition],
        "chance_within_set": 1 / params.K,
        "chance_top1": 1 / len(classes),
        "attack": attack,
        "strongest": strongest,
        "privacy": {k: attack[strongest]["mean"][k] for k in ("top1", "set_level", "within_set")},
        "privacy_std": {
            k: attack[strongest]["std"][k] for k in ("top1", "set_level", "within_set")
        },
        "overhead": summary,
        "per_site": per_site,
        "books": books,
    }


def _points(cfg: Exp3SimConfig) -> list[tuple[str, dict[str, Any], bool]]:
    """(name, knobs, on_grid) for every configuration of the sweep."""
    pts = [
        (f"K{k}-P{p}-D{d}-q{q:g}", {"K": k, "P": p, "delay_ms": d, "quantile": q}, True)
        for k in cfg.K
        for p in cfg.P
        for d in cfg.delay_ms
        for q in cfg.quantile
    ]
    ref = {k: (int(v) if k != "quantile" else float(v)) for k, v in cfg.ablations.reference.items()}
    for name, change in cfg.ablations.variants.items():
        pts.append((f"ablation-{name}", {**ref, **change}, False))
    return pts


def pareto_front(points: list[dict[str, Any]]) -> list[str]:
    """Names of the points not dominated in (BO, overall top-1): lower is better on both."""
    front = []
    for a in points:
        bo, acc = a["overhead"]["bo_total"], a["privacy"]["top1"]
        dominated = any(
            b["overhead"]["bo_total"] <= bo
            and b["privacy"]["top1"] <= acc
            and (b["overhead"]["bo_total"] < bo or b["privacy"]["top1"] < acc)
            for b in points
        )
        if not dominated:
            front.append(a["name"])
    return sorted(
        front, key=lambda n: next(p["overhead"]["bo_total"] for p in points if p["name"] == n)
    )


def choose_points(points: list[dict[str, Any]], front: list[str], demo_max_delay_ms: int) -> dict:
    """EXPERIMENTS §4 rule on the front (overall top-1 vs BO, ADR-007): (a) the knee, the point
    farthest from the line between the front's extremes, both axes scaled to the front's range;
    (b) the lowest-BO point; (c) the most private point whose delay budget is demo-acceptable."""
    by = {p["name"]: p for p in points}
    fp = [by[n] for n in front]
    xs = np.array([p["overhead"]["bo_total"] for p in fp])
    ys = np.array([p["privacy"]["top1"] for p in fp])
    chosen: dict[str, str] = {}
    if len(fp) >= 3:
        xn = (xs - xs.min()) / (np.ptp(xs) or 1.0)
        yn = (ys - ys.min()) / (np.ptp(ys) or 1.0)
        a = np.array([xn[0], yn[0]])
        b = np.array([xn[-1], yn[-1]])
        ab = b - a
        dist = np.abs(ab[0] * (yn - a[1]) - ab[1] * (xn - a[0])) / (np.linalg.norm(ab) or 1.0)
        chosen["knee"] = fp[int(np.argmax(dist))]["name"]
    chosen["lowest_bo"] = fp[int(np.argmin(xs))]["name"]
    demo = [p for p in fp if p["params"]["delay_ms"] <= demo_max_delay_ms]
    if demo:
        chosen["most_private_demo"] = min(demo, key=lambda p: p["privacy"]["top1"])["name"]
    return chosen


def sweep(
    cfg: Exp3SimConfig,
    design: Mode2Design,
    mcfg: ModelsConfig,
    data: Path | None = None,
    fresh: bool = False,
    only: list[str] | None = None,
    log=print,
) -> dict[str, Any]:
    data = data or data_dir()
    selector = cfg.selector.selector()
    recs, dhash = load_traces(data, selector)
    cache = artifacts_dir() / OUT_DIR
    partitions: dict[int, list[tuple[str, ...]]] = {}
    results = []
    for name, knobs, on_grid in _points(cfg):
        if only and name not in only:
            continue
        params = make_params(design, **knobs)
        cid = config_id(params, dhash)
        key = f"{name}-{cid}-s{SIM_VERSION}-{tabular.FEATURE_VERSION}"
        path = cache / f"{key}.json"
        if path.exists() and not fresh:
            doc = json.loads(path.read_text(encoding="utf-8"))
            log(f"{name}: cached")
        else:
            if params.K not in partitions:
                partitions[params.K] = partition_for(recs, design, params.K)
            doc = run_point(params, recs, partitions[params.K], cfg.algos, mcfg)
            write_json(path, doc)
            o, pv = doc["overhead"], doc["privacy"]
            log(
                f"{name}: top-1 {pv['top1']:.3f} set {pv['set_level']:.3f} within "
                f"{pv['within_set']:.3f} (1/K {1 / params.K:.3f}) BO {o['bo_total']:.3f} "
                f"forced {o['forced_cell_share']:.3f} routed {o['routed_to_own_set']:.3f}"
            )
        doc.update({"name": name, "config_id": cid, "on_grid": on_grid})
        results.append(doc)
    grid = [r for r in results if r["on_grid"]]
    front = pareto_front(grid) if grid else []
    chosen = choose_points(grid, front, cfg.demo_max_delay_ms) if front else {}
    report = {
        "provenance": _prov("exp3-sim", selector.as_dict(), dhash, mcfg),
        "question": "Does morphing hold against a retrained attacker, and at what cost?",
        "approximations": APPROXIMATIONS,
        "protocol": "every m0 trace is shaped with a Mode 2 book (global schedule, templates, "
        "trie) built without its own round; sets per K from all m0 rounds "
        "(results/exp3_sim/sets.json); "
        "the attacker is retrained on the simulated traces with nested LORO (RF and XGB, the one "
        "with the higher mean top-1 is the point's attacker); std over the 5 outer folds",
        "metrics": "top1 = overall 12-way; set_level = predicted site in the true site's set; "
        "within_set = argmax over the true set's sites only, vs chance 1/K; bo_* = per-site median "
        "wire vs real bytes, mean over sites; to_sim = open-loop delay of the last real byte "
        "relative to the m0 trace duration (a lower bound); to_wire = defended trace end vs m0 "
        "end; forced/tail shares are of all cells",
        "front_rule": "Pareto front of (mean BO over sites, overall top-1 of the strongest "
        "attacker), lower is better on both (ADR-007); operating points: (a) knee, (b) lowest BO, "
        f"(c) most private with delay_ms <= {cfg.demo_max_delay_ms}",
        "design": design.model_dump(mode="json"),
        "points": [{k: v for k, v in r.items() if k not in ("per_site", "books")} for r in results],
        "front": front,
        "operating_points": chosen,
        "summary": _summary(results, chosen),
        "per_site": {r["name"]: r["per_site"] for r in results},
    }
    out = results_dir() / OUT_DIR
    if not only:
        write_json(out / "pareto.json", report)
        report["figures"] = [_figure(report, out)]
        write_json(out / "pareto.json", report)
        _write_points(report, design)
    return report


def _summary(results: list[dict[str, Any]], chosen: dict[str, str]) -> dict[str, Any]:
    """Headline numbers of each operating point by role, and of the ablations (for the results
    view's JSON pointers)."""
    by = {r["name"]: r for r in results}

    def row(r: dict[str, Any]) -> dict[str, Any]:
        p = r["params"]
        return {
            "name": r["name"],
            "K": p["K"],
            "P": p["P"],
            "delay_ms": p["delay_ms"],
            "quantile": p["quantile"],
            "routing": p["routing"],
            "attacker": r["strongest"],
            **r["privacy"],
            "chance_within_set": 1 / p["K"],
            "bo_total": r["overhead"]["bo_total"],
            "to_sim": r["overhead"]["to_sim"],
            "forced_cell_share": r["overhead"]["forced_cell_share"],
        }

    return {
        **{role: row(by[name]) for role, name in chosen.items()},
        "ablations": {r["name"]: row(r) for r in results if not r["on_grid"]},
    }


def _write_points(report: dict[str, Any], design: Mode2Design) -> None:
    """configs/mode2_points.yaml from the operating-point rule (task 8.10)."""
    by = {p["name"]: p for p in report["points"]}
    roles: dict[str, list[str]] = defaultdict(list)
    for role, name in report["operating_points"].items():
        roles[name].append(role)
    points = {}
    for name, rs in roles.items():
        p = by[name]
        points[name] = {
            "K": p["params"]["K"],
            "P": p["params"]["P"],
            "delay_ms": p["params"]["delay_ms"],
            "quantile": p["params"]["quantile"],
            "roles": rs,
            "sim_config_id": p["config_id"],
            "simulated": {
                "top1": round(p["privacy"]["top1"], 4),
                "set_level": round(p["privacy"]["set_level"], 4),
                "within_set": round(p["privacy"]["within_set"], 4),
                "chance_within_set": round(1 / p["params"]["K"], 4),
                "bo_total": round(p["overhead"]["bo_total"], 4),
                "to_sim": round(p["overhead"]["to_sim"], 4),
                "attacker": p["strongest"],
            },
            "sets": p["sets"],
        }
    head = (
        "# Mode 2 operating points (task 8.10), chosen by the rule in EXPERIMENTS §4 and\n"
        "# ADR-007 from the SIMULATED Pareto front in results/exp3_sim/pareto.json (written by\n"
        "# `cipherpeek eval exp3-sim`; numbers copied from that file, label SIMULATED).\n"
        "# Roles: knee = farthest from the line between the front's extremes (axes scaled to\n"
        "# the front); lowest_bo = the cheapest front point; most_private_demo = the lowest\n"
        "# top-1 on the front with delay_ms <= the demo limit. Design: configs/mode2.yaml.\n"
        "# Phase 9 runs these live: `primary` (the user's choice, kept across re-runs) gets 5\n"
        '# rounds x 6 visits and Act 3; the others 3 x 4 ("reduced").\n'
    )
    path = configs_dir() / "mode2_points.yaml"
    old = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else None
    doc: dict[str, Any] = {}
    if old and old.get("primary") in points:  # the user's choice survives a re-run
        doc["primary"] = old["primary"]
        doc["primary_chosen"] = old.get("primary_chosen")
    doc["points"] = points
    body = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)
    path.write_text(head + body, encoding="utf-8")


def _figure(report: dict[str, Any], out_dir: Path) -> str:
    import matplotlib.pyplot as plt

    pts = report["points"]
    grid = [p for p in pts if p["on_grid"]]
    ks = sorted({p["params"]["K"] for p in grid})
    markers = {1: "o", 2: "s", 4: "^"}
    fig, axes = plt.subplots(1, 2, figsize=(13, 5.2))
    for ax, key, ylabel in (
        (axes[0], "top1", "overall top-1 of the retrained attacker (12 sites)"),
        (axes[1], "within_set", "within-set accuracy (dashed: chance 1/K)"),
    ):
        for i, k in enumerate(ks):
            color = plots.SERIES[i % len(plots.SERIES)]
            for p in (q for q in grid if q["params"]["K"] == k):
                ax.scatter(
                    p["overhead"]["bo_total"],
                    p["privacy"][key],
                    s=18 + p["params"]["delay_ms"] / 6,
                    marker=markers.get(p["params"]["P"], "o"),
                    color=color,
                    alpha=0.85,
                    edgecolors="none",
                )
            if key == "within_set":
                ax.axhline(1 / k, color=color, linewidth=1, linestyle=(0, (4, 3)))
        for p in (q for q in pts if not q["on_grid"]):
            ax.scatter(
                p["overhead"]["bo_total"],
                p["privacy"][key],
                s=40,
                facecolors="none",
                edgecolors=plots.INK2,
                linewidths=1,
            )
            ax.annotate(
                p["name"].removeprefix("ablation-"),
                (p["overhead"]["bo_total"], p["privacy"][key]),
                fontsize=6,
                color=plots.INK2,
                xytext=(3, 3),
                textcoords="offset points",
            )
        ax.set_xlabel("bandwidth overhead (mean over sites of per-site median)")
        ax.set_ylabel(ylabel)
        ax.set_ylim(0, 1.05)
        ax.grid(color=plots.GRID, linewidth=0.8)
        ax.set_axisbelow(True)
        plots._style(ax)
    by = {p["name"]: p for p in grid}
    front = [by[n] for n in report["front"]]
    axes[0].plot(
        [p["overhead"]["bo_total"] for p in front],
        [p["privacy"]["top1"] for p in front],
        color=plots.INK,
        linewidth=1,
    )
    for role, name in report["operating_points"].items():
        p = by[name]
        axes[0].annotate(
            f"{name} ({role})",
            (p["overhead"]["bo_total"], p["privacy"]["top1"]),
            fontsize=7,
            color=plots.INK,
            xytext=(6, -10),
            textcoords="offset points",
        )
    handles = [
        plt.Line2D([], [], color=plots.SERIES[i % 4], marker="o", linestyle="", label=f"K={k}")
        for i, k in enumerate(ks)
    ]
    handles += [
        plt.Line2D([], [], color=plots.INK2, marker=m, linestyle="", label=f"P={p}")
        for p, m in markers.items()
    ]
    handles += [
        plt.Line2D(
            [],
            [],
            color=plots.INK2,
            marker="o",
            markerfacecolor="none",
            linestyle="",
            label="ablation (not on the front)",
        ),
        plt.Line2D([], [], color=plots.INK, label="Pareto front"),
    ]
    axes[0].legend(handles=handles, frameon=False, fontsize=7, loc="upper right")
    axes[0].set_title(
        "marker size grows with the delay budget", color=plots.INK2, fontsize=9, loc="left"
    )
    fig.suptitle(
        "Exp 3 (SIMULATED) · Mode 2 morphing vs a retrained attacker: privacy vs bandwidth\n"
        "m0 traces shaped offline with books built without their own round · nested LORO",
        color=plots.INK,
        fontsize=11,
        x=0.01,
        ha="left",
    )
    fig.tight_layout()
    plots._badge(fig, SIMULATED)
    return rel(Path(plots._save(fig, out_dir / "pareto.png")))
