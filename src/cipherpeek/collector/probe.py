"""Site probe (task 3.2): load each candidate site `probe.visits` times through the tunnel with
the real visit procedure and quality rules, then summarise per site in
`results/phase3/site_probe.json` (label LIVE). The user approves the site list from this evidence.

Probe visits use their own mode tag `probe-<run_id>` (traces under data/traces/<env>/probe-…/,
lines in data/probe/phase3/<run_id>/visits.jsonl), so they never mix with a dataset. The results
file names sites by label only: no URLs or hosts (final host is a boolean).
"""

import statistics
from collections import Counter
from pathlib import Path
from typing import Any

from cipherpeek.collector import index
from cipherpeek.collector.config import Site
from cipherpeek.collector.plan import Slot, plan
from cipherpeek.collector.quality import REASONS, Verdict
from cipherpeek.collector.run import Session, execute, index_record
from cipherpeek.collector.visit import VisitOutcome
from cipherpeek.common.provenance import git_sha, run_id, utc_now, write_json

RECOMMENDATION_RULE = "keep if every probe visit passed the quality rules, else replace"


def dist(values: list[float]) -> dict[str, Any]:
    vals = [float(v) for v in values if v is not None]
    if not vals:
        return {"n": 0}
    mean = statistics.fmean(vals)
    return {
        "n": len(vals),
        "mean": round(mean, 4),
        "min": round(min(vals), 4),
        "max": round(max(vals), 4),
        "cv": round(statistics.pstdev(vals) / mean, 4) if mean else None,
    }


def summarise_site(site: Site, spare: bool, rows: list[index.IndexRecord]) -> dict[str, Any]:
    ok = [r for r in rows if r.status == "ok"]
    loaded = [r for r in rows if r.nav_error is None]
    return {
        "site_id": site.id,
        "kind": site.kind,
        "group_hint": site.group_hint,
        "spare": spare,
        "visits": len(rows),
        "ok": len(ok),
        "recommendation": "keep" if rows and len(ok) == len(rows) else "replace",
        "reasons": dict(Counter(r.reject_reason for r in rows if r.reject_reason)),
        "loaded": len(loaded),
        "nav_errors": dict(Counter(r.nav_error for r in rows if r.nav_error)),
        "http_status": sorted({r.http_status for r in loaded if r.http_status is not None}),
        "final_host_ok": sum(1 for r in loaded if r.final_host_ok),
        "captcha": sum(1 for r in rows if r.captcha),
        "consent": sum(1 for r in rows if r.consent),
        "cap_hit": sum(1 for r in rows if r.cap_hit),
        "end_reasons": dict(Counter(r.end_reason for r in rows if r.end_reason)),
        "n_packets": dist([r.n_packets for r in ok]),
        "bytes_in": dist([r.bytes_in for r in ok]),
        "duration_s": dist([r.duration_s for r in ok]),
        "load_event_s": dist([r.load_event_s for r in loaded]),
        "start_offset_s": dist([r.start_offset_s for r in rows if r.start_offset_s is not None]),
    }


def run_probe(
    s: Session, env: str, candidates: list[Site], spare_ids: set[str], out: Path
) -> dict[str, Any]:
    rid = run_id()
    mode_tag = f"probe-{rid}"
    visits = s.cfg.probe.visits
    slots = plan(candidates, range(1, visits + 1), 1, 1, s.cfg.rounds.seed)
    lines_path = s.data / "probe" / "phase3" / rid / "visits.jsonl"
    rows: dict[str, list[index.IndexRecord]] = {c.id: [] for c in candidates}

    def record(slot: Slot, attempt: int, o: VisitOutcome, v: Verdict) -> None:
        r = index_record(s, slot, attempt, o, v, env, mode_tag, 0)
        index.append(lines_path, r)
        rows[slot.site_id].append(r)

    limits = {x.key: 1 for x in slots}  # no retries: the probe measures the raw failure rate
    summary = execute(s, slots, {}, limits, env, mode_tag, 0, record, label="probe ")
    pre = s.launcher.preflight_result
    assert pre is not None
    sites = [summarise_site(c, c.id in spare_ids, rows[c.id]) for c in candidates]
    result = {
        "experiment": "phase3-site-probe",
        "label": "LIVE",
        "created_at": utc_now(),
        "git_sha": git_sha(),
        "run_id": rid,
        "raw_data": f"data/probe/phase3/{rid}/ (local only, gitignored)",
        "env": env,
        "versions": {
            "chromium": pre.chromium_version,
            "collector_version": s.collector_version,
            "segmenter_version": s.seg.version,
        },
        "protocol": {
            "visits_per_site": visits,
            "retries": 0,
            "seed": s.cfg.rounds.seed,
            "min_site_gap_s": s.cfg.rounds.min_site_gap_s,
            "quality_reasons": list(REASONS),
            "recommendation_rule": RECOMMENDATION_RULE,
            "user_agent_overridden": pre.user_agent is not None,
        },
        "totals": {
            "attempts": summary.attempts,
            "ok": summary.ok,
            "quarantined": dict(summary.quarantined),
            "sites_keep": sum(1 for x in sites if x["recommendation"] == "keep"),
            "sites_replace": sum(1 for x in sites if x["recommendation"] == "replace"),
        },
        "sites": sites,
    }
    write_json(out, result)
    return result
