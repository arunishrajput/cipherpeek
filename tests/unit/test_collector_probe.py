"""Probe summaries (task 3.2): the per-site recommendation rule and re-summarising a saved run."""

import json
from pathlib import Path

from collector_fakes import record

from cipherpeek.collector import index
from cipherpeek.collector.config import Site
from cipherpeek.collector.plan import Slot
from cipherpeek.collector.probe import summarise_run, summarise_site

SITE = Site(id="aa", url="https://aa.org/", kind="monitored", group_hint="g", notes="")


def rows(*specs: dict) -> list[index.IndexRecord]:
    return [record(Slot(f"r0{i + 1}", "aa", "monitored", 1), **kw) for i, kw in enumerate(specs)]


def test_keep_only_if_every_visit_passed_without_a_cap() -> None:
    assert summarise_site(SITE, False, rows({}, {}, {}))["recommendation"] == "keep"
    bad = rows({}, {"status": "quarantined", "reject_reason": "captcha"}, {})
    s = summarise_site(SITE, False, bad)
    assert s["recommendation"] == "replace" and s["reasons"] == {"captcha": 1} and s["ok"] == 2
    capped = rows({}, {"cap_hit": True, "flags": ["cap_hit"]}, {})
    assert summarise_site(SITE, False, capped)["recommendation"] == "replace"
    assert summarise_site(SITE, False, [])["recommendation"] == "replace"


def test_summaries_carry_labels_not_hosts(tmp_path: Path) -> None:
    run = tmp_path / "20261213T000000Z"
    for r in rows({}, {}, {}):
        index.append(run / "visits.jsonl", r)
    meta = {
        "env": "home-wifi",
        "visits": 3,
        "chromium": "160",
        "collector_version": "1-x",
        "segmenter_version": "1-y",
        "user_agent_overridden": True,
        "seed": 1,
        "min_site_gap_s": 60,
    }
    (run / "meta.json").write_text(json.dumps(meta))
    out = tmp_path / "probe.json"
    res = summarise_run(run, [SITE], set(), out)
    assert res["totals"]["ok"] == 3 and res["sites"][0]["recommendation"] == "keep"
    text = out.read_text()
    assert "aa.org" not in text and "https://" not in text
