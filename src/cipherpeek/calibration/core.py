"""Calibration evaluation and apply (task 11.4, ADR-019).

Per demo mode, the venue's last round is held out and three final models (the live algorithm)
are scored on it with their own open-world threshold τ:

  home            trained on the home data only: what the demo runs without calibration
  home_no_timing  the same without the timing feature group: the "no calibration" option
  calibrated      home + the venue's other rounds (venue rounds are their own CV groups)

`apply` then registers final + early models of one variant (calibrated: home + every venue
round; no-timing: home only) and points configs/live.yaml at them.
"""

import time
from collections import defaultdict
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import numpy as np

from cipherpeek.calibration.config import CalibrationConfig
from cipherpeek.common import index
from cipherpeek.common.provenance import git_sha, utc_now
from cipherpeek.models import registry
from cipherpeek.models.config import ModelsConfig
from cipherpeek.models.cv import FoldError
from cipherpeek.models.dataset import (
    ENV_SEP,
    KINDS,
    UNMONITORED,
    Dataset,
    Selector,
    load,
    subset,
)
from cipherpeek.models.metrics import ow_decision
from cipherpeek.models.train import library_versions, live_entries, train, train_one

VARIANTS = ("home", "home_no_timing", "calibrated")
Variant = Literal["calibrated", "no-timing"]
MB = 1e6


def score(model: Any, meta: dict[str, Any], test: Dataset) -> dict[str, Any]:
    """Open-world outcome on the held-out round at the model's own τ (EXPERIMENTS §3.2)."""
    classes = list(meta["classes"])
    labels = test.labels(open_world=True)
    missing = sorted(set(labels) - set(classes))
    if missing:
        raise ValueError(f"test labels {missing} are not classes of {meta['model_id']}")
    y = np.array([classes.index(lab) for lab in labels])
    proba = np.asarray(model.predict_proba(test.X), dtype=np.float64)
    pred, sc = ow_decision(proba, classes.index(UNMONITORED))
    tau = float(meta["open_world"]["threshold"])
    flagged = sc >= tau
    mon = test.kinds == "monitored"
    right = pred == y
    out: dict[str, Any] = {
        "threshold": tau,
        "n_monitored": int(mon.sum()),
        "n_unmonitored": int((~mon).sum()),
        "top1_monitored": float(right[mon].mean()) if mon.any() else None,
        "correct": float((flagged & right)[mon].mean()) if mon.any() else None,
        "unknown": float((~flagged)[mon].mean()) if mon.any() else None,
        "wrong_site": float((flagged & ~right)[mon].mean()) if mon.any() else None,
        "fpr": float(flagged[~mon].mean()) if (~mon).any() else None,
    }
    per_site: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for site, ok in zip(test.site_ids[mon], (flagged & right)[mon], strict=True):
        per_site[str(site)][0] += int(ok)
        per_site[str(site)][1] += 1
    out["correct_by_site"] = {s: {"correct": c, "n": n} for s, (c, n) in sorted(per_site.items())}
    return out


def collection_summary(records: list[index.IndexRecord], env: str, tag: str) -> dict[str, Any]:
    """Attempts, wall time and bytes through the tunnel of one mode's calibration collection
    (from the index: every attempt, OK or not, counts towards time and data)."""
    rows = [r for r in records if r.env == env and r.mode_tag == tag]
    if not rows:
        return {"attempts": 0}
    starts = [datetime.fromisoformat(r.collected_at).timestamp() for r in rows]
    ends = [s + r.visit_s for s, r in zip(starts, rows, strict=True)]
    wire = sum(
        (r.tunnel_counters or {}).get("up_wire", 0) + (r.tunnel_counters or {}).get("down_wire", 0)
        for r in rows
    )
    return {
        "attempts": len(rows),
        "ok": sum(r.status == "ok" for r in rows),
        "ok_monitored": sum(r.status == "ok" and r.kind == "monitored" for r in rows),
        "ok_unmonitored": sum(r.status == "ok" and r.kind == "unmonitored" for r in rows),
        "rounds": sorted({r.round_id for r in rows}),
        "first_attempt_at": min(rows, key=lambda r: r.collected_at).collected_at,
        "wall_s": round(max(ends) - min(starts), 1),
        "wall_min": round((max(ends) - min(starts)) / 60, 1),
        "visit_s_sum": round(sum(r.visit_s for r in rows), 1),
        "mb_through_tunnel": round(wire / MB, 1),
    }


def evaluate_mode(
    tag: str,
    venue: str,
    cfg: CalibrationConfig,
    mcfg: ModelsConfig,
    data: Path,
    cache: Path | None,
    log: Callable[[str], None] = print,
) -> dict[str, Any]:
    both = load(Selector(f"{cfg.home_env}{ENV_SEP}{venue}", tag, KINDS), data, cache)
    in_venue = np.char.startswith(both.rounds.astype(str), f"{venue}/")
    rounds = sorted(set(both.rounds[in_venue].tolist()))
    out: dict[str, Any] = {"venue_rounds": rounds, "n_venue_traces": int(in_venue.sum())}
    if len(rounds) < 2:
        out["skipped"] = "needs 2 venue rounds: one to train on, one held out"
        return out
    held = rounds[-1]
    home = load(Selector(cfg.home_env, tag, KINDS), data, cache)
    test = subset(both, np.flatnonzero(both.rounds == held))
    train_rows = np.flatnonzero(both.rounds != held)
    algo, kept = cfg.fit.algo, cfg.fit.kept_groups()
    jobs = {
        "home": (home, None),
        "home_no_timing": (home, kept),
        "calibrated": (subset(both, train_rows), None),
    }
    out.update(held_out_round=held, home_data_hash=home.data_hash, data_hash=both.data_hash)
    out["variants"] = {}
    for name, (d, groups) in jobs.items():
        t0 = time.monotonic()
        model, meta = train_one(d, algo, "final", mcfg, groups)
        res = score(model, meta, test)
        res.update(n_train=len(d), train_s=round(time.monotonic() - t0, 1))
        if groups is not None:
            res["feature_groups"] = list(groups)
        out["variants"][name] = res
        log(
            f"  {tag} {name:<15} correct {res['correct']:.3f}  unknown {res['unknown']:.3f}  "
            f"wrong site {res['wrong_site']:.3f}  "
            f"(n {res['n_monitored']}, τ {res['threshold']:.3f})"
        )
    return out


def recommend(evaluation: dict[str, Any], min_gain: float = 0.0) -> dict[str, Any]:
    """The variant with the most correct final verdicts (pooled over the evaluated modes), but a
    change from home only if it gains at least `min_gain` of them; otherwise home (nothing to
    change). A rule over measured numbers."""
    totals = {v: [0.0, 0] for v in VARIANTS}
    for ev in evaluation.values():
        for v, res in (ev.get("variants") or {}).items():
            totals[v][0] += res["correct"] * res["n_monitored"]
            totals[v][1] += res["n_monitored"]
    pooled = {v: (c / n if n else None) for v, (c, n) in totals.items()}
    scored = [v for v in VARIANTS if pooled[v] is not None]
    best = max(scored, key=lambda v: (pooled[v], -VARIANTS.index(v))) if scored else None
    home = pooled["home"]
    if best not in (None, "home") and home is not None and pooled[best] - home < min_gain:
        best = "home"
    return {
        "rule": "most correct final verdicts on the held-out venue round, pooled over modes; "
        f"a change from home must gain at least {min_gain:g} of them, else home",
        "min_gain": min_gain,
        "pooled_correct": pooled,
        "n_monitored": totals["home"][1],
        "variant": best,
    }


def fit(
    venue: str,
    cfg: CalibrationConfig,
    mcfg: ModelsConfig,
    data: Path,
    cache: Path | None = None,
    log: Callable[[str], None] = print,
) -> dict[str, Any]:
    """The whole evaluation -> the results/calibration/<env>.json document."""
    t0 = time.monotonic()
    records = index.read(index.index_path(data))
    collection = {tag: collection_summary(records, venue, tag) for tag in cfg.collect.modes}
    evaluation = {}
    for tag in cfg.collect.modes:
        if not collection[tag].get("ok"):
            evaluation[tag] = {"skipped": "no OK venue traces for this mode"}
            continue
        try:
            evaluation[tag] = evaluate_mode(tag, venue, cfg, mcfg, data, cache, log)
        except (ValueError, FoldError) as exc:  # e.g. a venue round without some site
            evaluation[tag] = {"error": f"{type(exc).__name__}: {exc}"}
            log(f"  {tag}: not evaluated ({exc})")
    done = [c for c in collection.values() if c.get("attempts")]
    totals = {
        "attempts": sum(c["attempts"] for c in done),
        "wall_s": round(sum(c["wall_s"] for c in done), 1),
        "wall_min": round(sum(c["wall_s"] for c in done) / 60, 1),
        "mb_through_tunnel": round(sum(c["mb_through_tunnel"] for c in done), 1),
    }
    return {
        "provenance": {
            "experiment": "venue-calibration",
            "label": "LIVE",
            "created_at": utc_now(),
            "git_sha": git_sha(),
            "data_selector": {
                "env": [cfg.home_env, venue],
                "mode_tag": list(cfg.collect.modes),
                "kind": list(KINDS),
                "status": "ok",
            },
            "data_hash": {t: e.get("data_hash") for t, e in evaluation.items()},
            "versions": library_versions(),
            "seeds": mcfg.seeds.model_dump(),
        },
        "what": (
            "Venue calibration (task 11.4): a small collection on the venue network; its last "
            "round is held out and scored with the home model, a timing-free home model and a "
            "home + venue model (open-world outcome at each model's own threshold)"
        ),
        "venue_env": venue,
        "config": cfg.model_dump(mode="json"),
        "collection": {"by_mode": collection, "total": totals},
        "evaluation": evaluation,
        "recommendation": recommend(evaluation, cfg.fit.min_gain),
        "fit_s": round(time.monotonic() - t0, 1),
    }


def apply(
    variant: Variant,
    cfg: CalibrationConfig,
    mcfg: ModelsConfig,
    venue: str | None = None,
    data: Path | None = None,
    log: Callable[[str], None] = print,
    root: Path | None = None,
    live: Path | None = None,
    cache: Path | None = None,
) -> list[registry.LiveEntry]:
    """Register final + early models of the variant for every demo mode and update
    configs/live.yaml (then `make up`; revert with `git checkout configs/live.yaml`)."""
    if variant == "calibrated" and not venue:
        raise ValueError("the calibrated variant needs the venue env")
    entries: list[registry.LiveEntry] = []
    for tag in cfg.collect.modes:
        if variant == "calibrated":
            sel = Selector(f"{cfg.home_env}{ENV_SEP}{venue}", tag, KINDS)
            groups = None
        else:
            sel = Selector(cfg.home_env, tag, KINDS)
            groups = cfg.fit.kept_groups()
        try:
            metas = train(
                sel, [cfg.fit.algo], mcfg, data=data, cache=cache, root=root, groups=groups
            )
        except ValueError as exc:
            log(f"  {tag}: skipped ({exc})")
            continue
        for m in metas:
            log(f"  {tag}: {m['model_id']} τ {m['open_world']['threshold']:.4f}")
        entries += live_entries(metas)
    if entries:
        registry.update_live_config(entries, live)
    return entries
