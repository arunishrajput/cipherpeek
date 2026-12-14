"""Build the demo video's data from the project's measured results and stored traces.

Run from the repo root:  uv run python video/scripts/extract.py

Writes
- video/src/data/results.json   every number the video shows, with its results/ JSON pointer + label
- video/src/data/traces.json    a few real (t, direction, length) traces for the packet visuals
- video/narration/script.json   the narration text, numbers filled in from results.json

Nothing here is typed in by hand: every number is read from results/**.json (CLAUDE.md rule 2), and
the narration's wording is checked against the values it describes (e.g. "every single time" only if
top-1 is exactly 1.0). Traces carry only (t, direction, length), the observer's view (THREAT_MODEL).
"""

from __future__ import annotations

import json
import subprocess
from collections import Counter
from pathlib import Path

import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[2]
OUT_DATA = ROOT / "video" / "src" / "data"
OUT_NARR = ROOT / "video" / "narration"
ENV = "home-wifi"
PRIMARY = "K3-P2-D500-q1"
M1 = "m1-62992b9a"
M2 = "m2-794bb4c0"


def ptr(rel: str, pointer: str):
    obj = json.loads((ROOT / rel).read_text())
    for part in pointer.strip("/").split("/"):
        obj = obj[int(part)] if isinstance(obj, list) else obj[part]
    return obj


values: dict[str, dict] = {}


def val(key: str, rel: str, pointer: str, label: str = "LIVE"):
    v = ptr(rel, pointer)
    values[key] = {"value": v, "source": f"{rel}#{pointer}", "label": label}
    return v


# --- Exp 1: closed world, Mode 0 -------------------------------------------------------------
E1 = "results/exp1/metrics.json"
rf0 = val("exp1_rf_top1", E1, "/results/rf/full/mean/top1")
chance12 = val("chance_top1", E1, "/controls/shuffled_labels/chance_top1")
val("exp1_n_traces", E1, "/provenance/n_traces")
val("exp1_classes", E1, "/classes")
val("exp1_rounds", E1, "/rounds")
val("exp1_n_features", E1, "/results/rf/full/n_features")
val("exp1_feature_groups", E1, "/results/rf/full/feature_groups")
val("exp1_shuffled_rf", E1, "/controls/shuffled_labels/rf/mean/top1")

# --- Exp 2: Mode 1 padding -------------------------------------------------------------------
E2 = "results/exp2/metrics.json"
zs = val("exp2_rf_zero_shot", E2, "/results/rf/zero_shot/mean/top1")
aw = val("exp2_rf_aware", E2, "/results/rf/aware/mean/top1")
val("exp2_imp_rf_m0", E2, "/importance_groups/rf/m0")
val("exp2_imp_rf_m1", E2, "/importance_groups/rf/m1")
bo1 = val("m1_bo", "results/exp2/overhead_m1.json", "/summary/bo_total/mean_over_sites")
H = "results/phase7/mode1_size_hist.json"
val("m1_buckets", H, "/buckets")
val("m1_bucket_packet_lengths", H, "/bucket_packet_lengths")
val("m1_distinct_down_m0", H, "/directions/down/m0/distinct_lengths")
val("m1_distinct_down_m1", H, "/directions/down/m1/distinct_lengths")
val("m1_on_bucket_down", H, "/directions/down/m1/on_bucket_share")
OI = "results/exp3/overhead_interleaved.json"
val("m1_to_page", OI, f"/modes/{M1}/summary/to_page_load/mean_over_sites")

# --- Exp 3: Mode 2 morphing, primary point ---------------------------------------------------
E3 = "results/exp3/metrics.json"
P = f"/points/{PRIMARY}"
K = val("m2_K", E3, f"{P}/K")
val("m2_P", E3, f"{P}/P")
val("m2_delay_ms", E3, f"{P}/delay_ms")
sets = val("m2_sets", E3, f"{P}/sets")
within = val("m2_within", E3, f"{P}/privacy/within_set")
chance3 = val("m2_chance_within", E3, f"{P}/chance_within_set")
val("m2_set_level", E3, f"{P}/privacy/set_level")
sim_within = val("m2_sim_within", E3, f"{P}/simulated/within_set", label="SIMULATED")
val("m2_attacker", E3, f"{P}/strongest")
val("m2_gap_within", E3, f"{P}/sim_vs_live_gap/within_set", label="LIVE − SIMULATED")
bo2 = val("m2_bo", E3, f"{P}/overhead_vs_m0/summary/bo_total/mean_over_sites")
to2 = val("m2_to_page", OI, f"/modes/{M2}/summary/to_page_load/mean_over_sites")
val("m2_routed_own_set", E3, f"{P}/mode2_live")

# --- Live system + reproducibility -----------------------------------------------------------
LE = "results/phase5/live_e2e_m0.json"
val("live_final_correct", LE, "/summary/final/correct")
val("live_final_n", LE, "/summary/final/n")
val("live_final_in_top3", LE, "/summary/final/in_top3")
val("live_final_p50_ms", "results/perf/live_latency.json", "/stages/final/p50")
CR = "results/repro/clean_room.json"
cr_n = val("cr_compared", CR, "/summary/exact_compared")
cr_ok = val("cr_matched", CR, "/summary/exact_matched")
val("cr_figures_identical", CR, "/summary/figures_identical")
val("cr_figures_compared", CR, "/summary/figures_compared")

# --- Narration, filled from the values above and checked against them -----------------------
WORDS = {2: "two", 3: "three", 4: "four", 6: "six", 12: "twelve"}


def pct(x: float) -> str:
    return f"{round(x * 100):d}"


assert rf0 == 1.0, "narration says 'every single time': Mode 0 top-1 must be exactly 1.0"
assert abs(sim_within - chance3) < 1e-9, "narration says the simulator 'predicted pure chance'"
assert within > chance3, "narration says real traffic leaks more than chance"
assert cr_n == cr_ok, "narration says 'reproduced all ... result files exactly'"
n_sites = len(ptr(E1, "/classes"))

fill = {
    "n_sites": WORDS[n_sites],
    "chance12": pct(chance12),
    "zero_shot": pct(zs),
    "aware": pct(aw),
    "bo1": pct(bo1),
    "K": WORDS[K],
    "within": pct(within),
    "chance3": pct(chance3),
    "bo2": pct(bo2),
    "to2": pct(to2),
    "cr_n": str(cr_n),
}
template = json.loads((OUT_NARR / "script.template.json").read_text())
script = {
    "voice": template["voice"],
    "scenes": [{"id": s["id"], "text": s["text"].format(**fill)} for s in template["scenes"]],
    "filled_from": {k: v for k, v in fill.items()},
}
(OUT_NARR / "script.json").write_text(json.dumps(script, indent=2, ensure_ascii=False) + "\n")

# --- Real traces for the visuals -------------------------------------------------------------
index = [json.loads(line) for line in (ROOT / "data" / "index.jsonl").open()]


def ok(tag: str, site: str):
    rows = [
        r
        for r in index
        if r["mode_tag"] == tag
        and r["site_id"] == site
        and r["status"] == "ok"
        and r["kind"] == "monitored"
        and r["env"] == ENV
    ]
    return sorted(rows, key=lambda r: (r["round_id"], r["slot"], r["attempt"]))


def first(tag: str, site: str, n_packets: int | None = None):
    rows = [r for r in ok(tag, site) if n_packets is None or r["n_packets"] == n_packets]
    return rows[0]


def load(row: dict) -> dict:
    path = (
        ROOT
        / "data"
        / "traces"
        / ENV
        / row["mode_tag"]
        / row["round_id"]
        / f"{row['trace_id']}.parquet"
    )
    t = pq.read_table(path, columns=["t", "direction", "length"]).to_pydict()
    t0 = t["t"][0]
    pk = [
        [round(a - t0, 4), int(d), int(n)]
        for a, d, n in zip(t["t"], t["direction"], t["length"], strict=True)
    ]
    return {
        "site": row["site_id"],
        "mode_tag": row["mode_tag"],
        "round": row["round_id"],
        "slot": row["slot"],
        "trace_id": row["trace_id"][:8],
        "n_packets": len(pk),
        "duration_s": round(pk[-1][0], 3),
        "packets": pk,
    }


traces: dict[str, dict] = {}
for site in ["github", "wikipedia", "python", "arxiv", "codeberg"]:
    traces[f"m0_{site}"] = load(first("m0", site))
traces["m1_github"] = load(first(M1, "github"))

# Mode 2: the set that holds python, and its most common load length (= one shared template)
the_set = next(s for s in sets if "python" in s)
common = Counter(r["n_packets"] for s in the_set for r in ok(M2, s)).most_common(1)[0][0]
for site in the_set:
    traces[f"m2_{site}"] = load(first(M2, site, common))

OUT_DATA.mkdir(parents=True, exist_ok=True)
head = subprocess.run(
    ["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True
)
(OUT_DATA / "results.json").write_text(
    json.dumps({"git_sha": head.stdout.strip(), "values": values}, indent=1) + "\n"
)
(OUT_DATA / "traces.json").write_text(
    json.dumps(
        {
            "selection": "first OK monitored trace (round, slot) per site; Mode 2: the set's most "
            "common load length, i.e. loads that followed the same shared template",
            "m2_set": the_set,
            "traces": traces,
        },
        separators=(",", ":"),
    )
)
print(
    "values:",
    len(values),
    "| traces:",
    {k: (v["n_packets"], v["duration_s"]) for k, v in traces.items()},
)
for s in script["scenes"]:
    print(f"[{s['id']}] {len(s['text'].split())} words: {s['text']}")
print("total words:", sum(len(s["text"].split()) for s in script["scenes"]))
