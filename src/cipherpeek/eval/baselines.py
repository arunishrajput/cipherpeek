"""Live TO baseline (EXPERIMENTS §3.4) → results/baselines/page_load_m0.json.

The dashboard's TO gauge compares a judge visit's page-load time (Navigation Timing
`loadEventEnd − startTime`, as the collector records it) with the median of the same site's OK
Mode 0 traces. This file holds those medians, per site, with their n and provenance. It is a
reference for the live gauge only: the fair, interleaved TO comes from the `overhead` dataset
(P9). Traces without a page-load time are left out and counted.
"""

import statistics
from collections import defaultdict
from typing import Any

from cipherpeek.common import index
from cipherpeek.common.paths import data_dir, results_dir
from cipherpeek.common.provenance import git_sha, utc_now, write_json
from cipherpeek.eval.config import SelectorConfig
from cipherpeek.eval.harness import LIVE

OUT = ("baselines", "page_load_m0.json")


def medians(records: list[index.IndexRecord]) -> dict[str, dict[str, Any]]:
    by_site: dict[str, list[float]] = defaultdict(list)
    missing: dict[str, int] = defaultdict(int)
    kinds: dict[str, str] = {}
    for r in records:
        kinds[r.site_id] = r.kind
        if r.page_load_ms is None:
            missing[r.site_id] += 1
        else:
            by_site[r.site_id].append(float(r.page_load_ms))
    return {
        site: {
            "kind": kinds[site],
            "n": len(by_site[site]),
            "n_without_page_load": missing[site],
            "median_ms": statistics.median(by_site[site]),
            "p25_ms": _quantile(by_site[site], 0.25),
            "p75_ms": _quantile(by_site[site], 0.75),
        }
        for site in sorted(kinds)
        if by_site[site]
    }


def _quantile(values: list[float], q: float) -> float:
    if len(values) == 1:
        return values[0]
    return statistics.quantiles(values, n=100, method="inclusive")[round(q * 100) - 1]


def run(sel: SelectorConfig) -> dict[str, Any]:
    data = data_dir()
    ok = [
        r
        for r in index.select(index.read(index.index_path(data)), sel.mode_tag, sel.env, "ok")
        if r.kind in sel.kinds
    ]
    if not ok:
        raise ValueError(f"no OK traces for {sel.env}/{sel.mode_tag} {list(sel.kinds)}")
    report = {
        "provenance": {
            "experiment": "baseline-page-load-m0",
            "label": LIVE,
            "created_at": utc_now(),
            "git_sha": git_sha(),
            "data_selector": {
                "env": sel.env,
                "mode_tag": sel.mode_tag,
                "kind": list(sel.kinds),
                "status": "ok",
            },
            "data_hash": index.data_hash(data, ok),
            "n_traces": len(ok),
        },
        "what": "median Navigation Timing page-load time (loadEventEnd - startTime) per site over "
        "the selected OK traces; the reference of the dashboard's live TO gauge "
        "(EXPERIMENTS §3.4)",
        "sites": medians(ok),
    }
    write_json(results_dir().joinpath(*OUT), report)
    return report
