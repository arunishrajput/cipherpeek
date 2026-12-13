"""Dataset report (task 3.10): `cipherpeek data report --mode-tag m0` →
`results/dataset/report_<tag>.json` + PNGs, generated from the index and the trace files only.

It counts OK traces per site × round, quarantine reasons, packet-count / duration / size
distributions, checks file integrity (every OK line has its file with the same row count; orphan
files are counted), computes the dataset hash used for provenance downstream, and evaluates the
Phase 3 dataset criteria. Sites are named by label only.
"""

import hashlib
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import numpy as np

from cipherpeek.collector import index
from cipherpeek.collector.config import SitesConfig
from cipherpeek.collector.index import IndexRecord
from cipherpeek.common.provenance import git_sha, utc_now, write_json
from cipherpeek.common.tracestore import read_trace, trace_path

# Chart chrome and colours: the dataviz reference palette (light surface).
INK, INK2, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
KIND_COLOURS = {"monitored": "#257de0", "unmonitored": "#f47230"}  # categorical slots 1, 2
SEQ_BLUES = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]


def _dist(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"n": 0}
    a = np.asarray(values, dtype=float)
    p = np.percentile(a, [5, 50, 95])
    return {
        "n": int(a.size),
        "min": float(a.min()),
        "p05": float(p[0]),
        "p50": float(p[1]),
        "p95": float(p[2]),
        "max": float(a.max()),
    }


def _file_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def trace_file(data: Path, r: IndexRecord, area: str = "traces") -> Path:
    return data / trace_path(r.env, r.mode_tag, r.round_id, r.trace_id, area=area).rel_path


def data_hash(data: Path, ok: list[IndexRecord]) -> str:
    """sha256 over sorted "<trace_id> <file sha256>" lines of the selected OK traces."""
    lines = sorted(f"{r.trace_id} {_file_sha(trace_file(data, r))}" for r in ok)
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


def integrity(data: Path, recs: list[IndexRecord], mode_tag: str, envs: set[str]) -> dict:
    ok = [r for r in recs if r.status == "ok"]
    missing = mismatched = 0
    for r in ok:
        f = trace_file(data, r)
        if not f.exists():
            missing += 1
        elif len(read_trace(f)) != r.n_packets:
            mismatched += 1
    q_present = sum(
        1 for r in recs if r.status != "ok" and trace_file(data, r, "quarantine").exists()
    )
    referenced = {trace_file(data, r) for r in ok}
    orphans = 0
    for env in envs:
        root = data / "traces" / env / mode_tag
        if root.exists():
            orphans += sum(1 for f in root.rglob("*.parquet") if f not in referenced)
    return {
        "ok_lines": len(ok),
        "ok_files_missing": missing,
        "ok_row_count_mismatch": mismatched,
        "quarantine_files_present": q_present,
        "orphan_trace_files": orphans,
        "note": "orphans are files written by a recording whose visit never got an index line "
        "(e.g. an interrupted run); they are ignored by pack and training",
    }


def build_report(
    data: Path, mode_tag: str, env: str | None, sites: SitesConfig, min_ok: int
) -> tuple[dict[str, Any], list[IndexRecord]]:
    recs = index.select(index.read(index.index_path(data)), mode_tag=mode_tag, env=env)
    if not recs:
        raise SystemExit(
            f"no index lines for mode tag {mode_tag!r}" + (f", env {env!r}" if env else "")
        )
    ok = [r for r in recs if r.status == "ok"]
    rounds = sorted({r.round_id for r in recs})
    configured = {s.id: s for s in sites.sites}
    by_site: dict[str, list[IndexRecord]] = defaultdict(list)
    for r in recs:
        by_site[r.site_id].append(r)

    site_rows = []
    for sid in [*configured, *sorted(set(by_site) - set(configured))]:
        rows = by_site.get(sid, [])
        good = [r for r in rows if r.status == "ok"]
        kind = configured[sid].kind if sid in configured else (rows[0].kind if rows else "?")
        site_rows.append(
            {
                "site_id": sid,
                "kind": kind,
                "in_config": sid in configured,
                "group_hint": configured[sid].group_hint if sid in configured else None,
                "attempts": len(rows),
                "ok": len(good),
                "ok_per_round": {rid: sum(1 for r in good if r.round_id == rid) for rid in rounds},
                "quarantined": dict(Counter(r.reject_reason for r in rows if r.status != "ok")),
                "quarantine_rate": round(1 - len(good) / len(rows), 4) if rows else None,
                "cap_hit": sum(1 for r in good if r.cap_hit),
                "n_packets": _dist([r.n_packets for r in good]),
                "duration_s": _dist([r.duration_s for r in good if r.duration_s is not None]),
                "bytes_in": _dist([r.bytes_in for r in good]),
                "load_event_s": _dist([r.load_event_s for r in good if r.load_event_s is not None]),
            }
        )

    mon = [x for x in site_rows if x["in_config"] and x["kind"] == "monitored"]
    unmon = [x for x in site_rows if x["in_config"] and x["kind"] == "unmonitored"]
    round_info = {}
    for rid in rounds:
        rr = [r for r in recs if r.round_id == rid]
        round_info[rid] = {
            "attempts": len(rr),
            "ok": sum(1 for r in rr if r.status == "ok"),
            "first_visit": min(r.collected_at for r in rr),
            "last_visit": max(r.collected_at for r in rr),
            "envs": sorted({r.env for r in rr}),
        }
    report = {
        "experiment": f"dataset-report-{mode_tag}",
        "label": "LIVE",
        "created_at": utc_now(),
        "git_sha": git_sha(),
        "data_selector": {"mode_tag": mode_tag, "env": env, "status": "ok"},
        "data_hash": data_hash(data, ok),
        "versions": {
            "chromium": dict(Counter(r.chromium_version for r in recs)),
            "collector_version": dict(Counter(r.collector_version for r in recs)),
            "segmenter_version": dict(Counter(r.segmenter_version for r in recs)),
        },
        "totals": {
            "attempts": len(recs),
            "ok": len(ok),
            "quarantined": len(recs) - len(ok),
            "ok_monitored": sum(x["ok"] for x in mon),
            "ok_unmonitored": sum(x["ok"] for x in unmon),
            "packets_in_ok_traces": sum(r.n_packets for r in ok),
        },
        "quarantine_reasons": dict(Counter(r.reject_reason for r in recs if r.status != "ok")),
        "flags_on_ok_traces": dict(Counter(f for r in ok for f in r.flags)),
        "rounds": round_info,
        "criteria": {
            "min_ok_per_monitored_site": min_ok,
            "monitored_sites": len(mon),
            "monitored_sites_meeting_min_ok": sum(1 for x in mon if x["ok"] >= min_ok),
            "monitored_sites_in_every_round": sum(
                1 for x in mon if all(v >= 1 for v in x["ok_per_round"].values())
            ),
            "rounds": len(rounds),
            "unmonitored_sites": len(unmon),
            "unmonitored_sites_with_traces": sum(1 for x in unmon if x["ok"] >= 1),
            "unmonitored_sites_in_every_round": sum(
                1 for x in unmon if all(v >= 1 for v in x["ok_per_round"].values())
            ),
        },
        "integrity": integrity(data, recs, mode_tag, {r.env for r in recs}),
        "sites": site_rows,
    }
    c = report["criteria"]
    c["met"] = (
        c["monitored_sites_meeting_min_ok"] == c["monitored_sites"]
        and c["monitored_sites_in_every_round"] == c["monitored_sites"]
        and c["unmonitored_sites_with_traces"] == c["unmonitored_sites"]
        and report["integrity"]["ok_files_missing"] == 0
        and report["integrity"]["ok_row_count_mismatch"] == 0
    )
    return report, recs


# --- figures ------------------------------------------------------------------------------------


def _style(ax: Any) -> None:
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(AXIS)
    ax.tick_params(colors=INK2, labelsize=8)
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def figures(report: dict[str, Any], recs: list[IndexRecord], out_dir: Path, tag: str) -> list[str]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import BoundaryNorm, ListedColormap

    plt.rcParams.update({"font.size": 9, "text.color": INK, "axes.labelcolor": INK2})
    sites = [x for x in report["sites"] if x["in_config"]]
    rounds = list(report["rounds"])
    sel = report["data_selector"]
    caption = f"LIVE · mode tag {tag} · env {sel['env'] or 'all'} · {report['created_at']}"
    paths = []

    # 1. OK traces per site x round (sequential blue, counts printed in each cell).
    m = np.array([[x["ok_per_round"].get(r, 0) for r in rounds] for x in sites])
    top = max(int(m.max()), 1)
    bounds = np.linspace(0, top + 1, len(SEQ_BLUES) + 1)
    fig, ax = plt.subplots(figsize=(max(6.5, 2.5 + 0.8 * len(rounds)), 0.9 + 0.26 * len(sites)))
    ax.imshow(
        m, cmap=ListedColormap(SEQ_BLUES), norm=BoundaryNorm(bounds, len(SEQ_BLUES)), aspect="auto"
    )
    for (i, j), v in np.ndenumerate(m):
        dark = v >= bounds[4]
        ax.text(
            j, i, str(v), ha="center", va="center", fontsize=8, color="#ffffff" if dark else INK
        )
    ax.set_xticks(range(len(rounds)), rounds)
    ax.set_yticks(range(len(sites)), [f"{x['site_id']} ({x['kind'][0]})" for x in sites])
    ax.tick_params(colors=INK2, labelsize=8, length=0)
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.set_title("OK traces per site and round", loc="left", fontsize=10, color=INK)
    fig.text(0.01, 0.005, caption + " · (m) monitored, (u) unmonitored", fontsize=7, color=INK2)
    fig.tight_layout(rect=(0, 0.02, 1, 1))
    paths.append(_save(fig, out_dir / f"report_{tag}_ok_by_site_round.png"))

    # 2. Quarantine reasons (single series).
    reasons = sorted(report["quarantine_reasons"].items(), key=lambda kv: kv[1])
    fig, ax = plt.subplots(figsize=(6, 0.9 + 0.3 * max(len(reasons), 1)))
    if reasons:
        names, counts = zip(*reasons, strict=True)
        ax.barh(names, counts, color=KIND_COLOURS["monitored"], height=0.6)
        for i, v in enumerate(counts):
            ax.text(v, i, f" {v}", va="center", fontsize=8, color=INK)
    else:
        ax.text(0.5, 0.5, "no quarantined attempts", ha="center", va="center", color=INK2)
        ax.set_yticks([])
    _style(ax)
    ax.set_xlabel("attempts")
    total = report["totals"]
    ax.set_title(
        f"Quarantine reasons ({total['quarantined']} of {total['attempts']} attempts)",
        loc="left",
        fontsize=10,
    )
    fig.text(0.01, 0.005, caption, fontsize=7, color=INK2)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    paths.append(_save(fig, out_dir / f"report_{tag}_quarantine_reasons.png"))

    # 3-4. Packet counts and durations per site (one chart each: never a dual axis).
    ok = [r for r in recs if r.status == "ok"]
    for field, label, log, fname in (
        ("n_packets", "packets per trace", True, "packets"),
        ("duration_s", "trace duration (s)", False, "duration"),
    ):
        fig, ax = plt.subplots(figsize=(7, 0.9 + 0.26 * len(sites)))
        for i, x in enumerate(sites):
            vals = [getattr(r, field) for r in ok if r.site_id == x["site_id"]]
            vals = [v for v in vals if v is not None]
            if not vals:
                continue
            colour = KIND_COLOURS.get(x["kind"], INK2)
            bp = ax.boxplot(
                vals,
                positions=[i],
                orientation="horizontal",
                widths=0.55,
                patch_artist=True,
                showfliers=True,
                flierprops={
                    "marker": "o",
                    "markersize": 3,
                    "markeredgewidth": 0,
                    "markerfacecolor": colour,
                },
                medianprops={"color": INK, "linewidth": 1.2},
                whiskerprops={"color": colour, "linewidth": 1},
                capprops={"color": colour, "linewidth": 1},
            )
            for patch in bp["boxes"]:
                patch.set(facecolor=colour, edgecolor=colour, alpha=0.55, linewidth=1)
        ax.set_yticks(range(len(sites)), [x["site_id"] for x in sites])
        ax.invert_yaxis()
        if log:
            ax.set_xscale("log")
        _style(ax)
        ax.set_xlabel(label)
        handles = [
            plt.Line2D([], [], color=c, marker="s", linestyle="", markersize=7, label=k)
            for k, c in KIND_COLOURS.items()
        ]
        ax.legend(handles=handles, loc="lower right", fontsize=8, frameon=False)
        ax.set_title(
            f"{label.capitalize()}, OK traces (box: quartiles, line: median)",
            loc="left",
            fontsize=10,
        )
        fig.text(0.01, 0.005, caption, fontsize=7, color=INK2)
        fig.tight_layout(rect=(0, 0.02, 1, 1))
        paths.append(_save(fig, out_dir / f"report_{tag}_{fname}.png"))
    return paths


def _save(fig: Any, path: Path) -> str:
    import matplotlib.pyplot as plt

    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=150, facecolor="#ffffff")
    plt.close(fig)
    return str(path)


def write_report(
    data: Path,
    mode_tag: str,
    env: str | None,
    sites: SitesConfig,
    min_ok: int,
    out_dir: Path,
    root: Path,
) -> dict[str, Any]:
    report, recs = build_report(data, mode_tag, env, sites, min_ok)
    pngs = figures(report, recs, out_dir, mode_tag)
    report["figures"] = [
        str(Path(p).relative_to(root)) if Path(p).is_relative_to(root) else p for p in pngs
    ]
    write_json(out_dir / f"report_{mode_tag}.json", report)
    return report
