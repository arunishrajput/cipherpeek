"""Headed-vs-collection browser parity (task 5.6, ADR-011) → results/phase5/parity_check.json.

The m0 models were trained on traces from the headless collection browser; the demo browser is
headed. `scripts/collect_parity.sh` collects both kinds of visit, interleaved in one session
(kind `parity`, tag `parity-m0`; never trained on). This scores the **live models exactly as the
observer runs them** (`observer.inference.LoadedModel`: τ and n from the meta) on each group:

  correct  = not unknown and the top-1 is the true site (the open-world TPR at τ, EXPERIMENTS §3.2)
  wrong    = not unknown and the top-1 is another site
  unknown  = the unknown rule fired
  top1     = the top-1 monitored site is the true one, whatever τ says (closed-world view)

The headless control separates the browser mode from drift since the m0 collection. The flag rule
(`flag_drop` in configs/experiments.yaml) was fixed before the parity data was collected. Counts
are reported with their n (small n). Traffic medians per site (packets, bytes, duration) show *how*
the groups differ, whatever the models say.
"""

import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from cipherpeek.common import index
from cipherpeek.common.paths import data_dir, results_dir
from cipherpeek.common.provenance import git_sha, utc_now, write_json
from cipherpeek.common.tracestore import read_trace
from cipherpeek.eval.config import ParityConfig
from cipherpeek.eval.harness import LIVE, rel
from cipherpeek.features import tabular
from cipherpeek.models import registry
from cipherpeek.models.train import library_versions
from cipherpeek.observer.inference import LoadedModel

GROUPS = {"headed": False, "headless": True}  # group name -> IndexRecord.headless
STAGE_VARIANT = {"final": "full", "early": "early"}  # Exp 1 / Exp 4 variant of each stage
TRAFFIC = ("n_packets", "bytes_out", "bytes_in", "duration_s")


def _rate(k: int, n: int) -> float | None:
    return k / n if n else None


def score(model: LoadedModel, traces: list, truth: list[str]) -> dict[str, Any]:
    c: Counter = Counter()
    per_site: dict[str, Counter] = defaultdict(Counter)
    for tr, site in zip(traces, truth, strict=True):
        p = model.predict(tr)
        top1 = p["top3"][0]["label"]
        verdict = "unknown" if p["unknown"] else ("correct" if top1 == site else "wrong")
        c[verdict] += 1
        c["top1"] += top1 == site
        per_site[site]["n"] += 1
        per_site[site][verdict] += 1
        if verdict == "wrong":
            per_site[site][f"as:{top1}"] += 1
    n = len(traces)
    return {
        "n": n,
        "correct": c["correct"],
        "wrong_site": c["wrong"],
        "unknown": c["unknown"],
        "top1_match": c["top1"],
        "correct_rate": _rate(c["correct"], n),
        "top1_rate": _rate(c["top1"], n),
        "per_site": {s: dict(v) for s, v in sorted(per_site.items())},
    }


def _medians(records: list[index.IndexRecord]) -> dict[str, dict[str, float]]:
    by_site: dict[str, list[index.IndexRecord]] = defaultdict(list)
    for r in records:
        by_site[r.site_id].append(r)
    return {
        s: {f: float(statistics.median(getattr(r, f) for r in rs)) for f in TRAFFIC}
        for s, rs in sorted(by_site.items())
    }


def traffic(groups: dict[str, list[index.IndexRecord]], m0: list[index.IndexRecord]) -> dict:
    """Per-site medians per group, and headed / headless ratios."""
    med = {g: _medians(rs) for g, rs in groups.items()}
    med["m0_training"] = _medians(m0)
    ratios = {}
    for site, h in med["headed"].items():
        ctl = med["headless"].get(site)
        if ctl:
            ratios[site] = {f: (h[f] / ctl[f] if ctl[f] else None) for f in TRAFFIC}
    return {"medians": med, "headed_over_headless": ratios}


def references(exp1: Path, exp4: Path) -> dict[str, Any]:
    """The CV results the parity numbers are compared with (cited by path)."""
    out: dict[str, Any] = {"exp1": rel(exp1), "exp4": rel(exp4)}
    e1 = json.loads(exp1.read_text()) if exp1.exists() else None
    e4 = json.loads(exp4.read_text()) if exp4.exists() else None
    for algo in ("rf", "xgb"):
        for stage, var in STAGE_VARIANT.items():
            key = f"{algo}/{stage}"
            out[key] = {
                "exp4_tpr_at_tau_mean": e4["results"][algo][var]["mean"]["tpr"] if e4 else None,
                "exp1_top1_mean": e1["results"][algo][var]["mean"]["top1"] if e1 else None,
            }
    return out


def run(
    cfg: ParityConfig,
    data: Path | None = None,
    live_path: Path | None = None,
    root: Path | None = None,
    out: Path | None = None,
    results: Path | None = None,
) -> dict[str, Any]:
    data = data or data_dir()
    results = results or results_dir()
    out = out or results / "phase5" / "parity_check.json"
    sel = cfg.selector
    every = index.read(index.index_path(data))
    lines = [
        r for r in every if r.mode_tag == sel.mode_tag and r.env == sel.env and r.kind == "parity"
    ]
    ok = [r for r in lines if r.status == "ok"]
    if not ok:
        raise ValueError(f"no OK parity traces for {sel.env}/{sel.mode_tag}")
    groups = {g: [r for r in ok if r.headless is flag] for g, flag in GROUPS.items()}
    attempts = {
        g: {
            "attempts": sum(1 for r in lines if r.headless is flag),
            "ok": len(groups[g]),
            "quarantined": dict(
                Counter(r.reject_reason for r in lines if r.headless is flag and r.status != "ok")
            ),
        }
        for g, flag in GROUPS.items()
    }
    seg_versions = {r.segmenter_version for r in ok}
    if len(seg_versions) != 1:
        raise ValueError(f"parity traces mix segmenter versions {sorted(map(str, seg_versions))}")
    seg = next(iter(seg_versions))
    assert seg is not None
    traces = {g: [read_trace(index.trace_file(data, r)) for r in rs] for g, rs in groups.items()}
    truth = {g: [r.site_id for r in rs] for g, rs in groups.items()}

    live = registry.load_live_config(live_path)
    models: dict[str, Any] = {}
    scores: dict[str, Any] = {}
    for algo in cfg.algos:
        entry = live.entry(cfg.model.mode_tag, cfg.model.attacker, algo)
        for stage in ("final", "early"):
            lm = LoadedModel.from_registry(getattr(entry, stage), stage, seg, root)
            key = f"{algo}/{stage}"
            models[key] = {"model_id": lm.model_id, "threshold": lm.threshold, "n": lm.truncate_n}
            scores[key] = {g: score(lm, traces[g], truth[g]) for g in GROUPS}

    primary = scores[f"{cfg.primary_algo}/final"]
    h, c = primary["headed"]["correct_rate"], primary["headless"]["correct_rate"]
    drop = None if h is None or c is None else c - h
    m0 = [
        r
        for r in every
        if r.mode_tag == cfg.model.mode_tag
        and r.env == sel.env
        and r.status == "ok"
        and r.kind == "monitored"
    ]
    report = {
        "provenance": {
            "experiment": "parity",
            "label": LIVE,
            "created_at": utc_now(),
            "git_sha": git_sha(),
            "data_selector": {**sel.model_dump(), "kind": ["parity"], "status": "ok"},
            "data_hash": index.data_hash(data, ok),
            "n_traces": len(ok),
            "versions": {
                "feature": tabular.FEATURE_VERSION,
                "segmenter": seg,
                **library_versions(),
            },
            "collected": [min(r.collected_at for r in ok), max(r.collected_at for r in ok)],
            "chromium_version": sorted({r.chromium_version for r in ok}),
        },
        "question": "Do the m0 models (trained on headless collection traces) still recognise "
        "sites loaded by the headed demo browser? (ADR-011)",
        "design": "rounds alternate headed / headless in one session (scripts/collect_parity.sh); "
        "the headless rounds are a control for drift since the m0 collection",
        "scoring": "the live models as the observer runs them: correct = not unknown and top-1 is "
        "the true site (TPR at τ); top1 = top-1 is the true site ignoring τ",
        "attempts": attempts,
        "models": models,
        "results": scores,
        "references": references(
            results / "exp1" / "metrics.json", results / "exp4" / "metrics.json"
        ),
        "flag_rule": {
            "primary": f"{cfg.primary_algo}/final",
            "flag_drop": cfg.flag_drop,
            "headed_correct_rate": h,
            "headless_correct_rate": c,
            "drop": drop,
            "flagged": drop is not None and drop > cfg.flag_drop,
        },
        "traffic": traffic(groups, m0),
    }
    write_json(out, report)
    report["file"] = rel(out)
    return report
