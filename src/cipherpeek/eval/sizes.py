"""Task 7.6: do Mode 1 packet sizes cluster at the buckets? → results/phase7/mode1_size_hist.*

Reads the stored traces (what the observer recorded: TCP payload length per packet) of a Mode 0
and a Mode 1 selection and counts lengths per direction. A Mode 1 frame of b bytes travels as one
TLS record of b + 22 B in one TCP segment, so "on a bucket" means a length in {b + 22}. Lengths
that aren't are where TCP put several queued records into one segment (ADR-016).
"""

from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np

from cipherpeek.common import index
from cipherpeek.common.paths import data_dir, results_dir
from cipherpeek.common.provenance import git_sha, utc_now, write_json
from cipherpeek.common.tracestore import read_trace
from cipherpeek.eval import plots
from cipherpeek.eval.config import SizeHistConfig
from cipherpeek.eval.harness import LIVE, rel
from cipherpeek.models.dataset import select_records
from cipherpeek.tunnel.config import TunnelConfig, load_tunnel_config

DIRECTIONS = {"up": 1, "down": -1}
TOP_OFF = 10  # most frequent off-bucket lengths listed in the JSON


def _counts(data: Path, recs: list[index.IndexRecord]) -> dict[str, Counter]:
    out = {d: Counter() for d in DIRECTIONS}
    for r in recs:
        tr = read_trace(index.trace_file(data, r))
        for name, sign in DIRECTIONS.items():
            out[name].update(tr["length"][tr["direction"] == sign].tolist())
    return out


def _summary(c: Counter, on: set[int]) -> dict[str, Any]:
    total = sum(c.values())
    hit = sum(v for k, v in c.items() if k in on)
    off = sorted(((k, v) for k, v in c.items() if k not in on), key=lambda kv: (-kv[1], kv[0]))
    return {
        "packets": total,
        "on_bucket": hit,
        "on_bucket_share": hit / total if total else None,
        "per_bucket": {str(b): c.get(b, 0) for b in sorted(on)},
        "distinct_lengths": len(c),
        "top_off_bucket": [{"length": k, "count": v} for k, v in off[:TOP_OFF]],
    }


def run(
    cfg: SizeHistConfig,
    tcfg: TunnelConfig | None = None,
    data: Path | None = None,
    out_dir: Path | None = None,
) -> dict[str, Any]:
    tcfg = tcfg or load_tunnel_config()
    data = data or data_dir()
    out_dir = out_dir or results_dir() / "phase7"
    sizes = {b + tcfg.network.tls_record_overhead_bytes for b in tcfg.shaping.mode1.buckets}
    sels = {"m0": cfg.baseline.selector(), "m1": cfg.defended.selector()}
    recs = {k: select_records(data, s) for k, s in sels.items()}
    counts = {k: _counts(data, r) for k, r in recs.items()}
    report: dict[str, Any] = {
        "provenance": {
            "experiment": "phase7-mode1-size-hist",
            "label": LIVE,
            "created_at": utc_now(),
            "git_sha": git_sha(),
            "data_selector": {k: s.as_dict() for k, s in sels.items()},
            "data_hash": {k: index.data_hash(data, r) for k, r in recs.items()},
            "n_traces": {k: len(r) for k, r in recs.items()},
        },
        "what": "TCP payload length per packet in the stored traces, per direction (up = client "
        "to exit). A bucket of b bytes is a packet of b + 22 B (one frame = one TLS record = one "
        "segment, ARCHITECTURE §5)",
        "buckets": list(tcfg.shaping.mode1.buckets),
        "bucket_packet_lengths": sorted(sizes),
        "directions": {d: {k: _summary(counts[k][d], sizes) for k in counts} for d in DIRECTIONS},
    }
    fig = _figure(report, counts, sizes, tcfg.network.mss, out_dir / "mode1_size_hist.png")
    report["figures"] = [rel(Path(fig))]
    write_json(out_dir / "mode1_size_hist.json", report)
    return report


def _figure(
    report: dict[str, Any],
    counts: dict[str, dict[str, Counter]],
    sizes: set[int],
    mss: int,
    path: Path,
) -> str:
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(2, 1, figsize=(10, 6), sharex=True)
    edges = np.arange(0, mss + 17, 16)
    labels = {"m0": "Mode 0 (no defense)", "m1": "Mode 1 (bucket padding)"}
    for ax, d in zip(axes, DIRECTIONS, strict=True):
        for i, k in enumerate(("m0", "m1")):
            c = counts[k][d]
            total = sum(c.values()) or 1
            lengths = np.fromiter(c.keys(), dtype=float)
            weights = np.fromiter(c.values(), dtype=float) / total
            ax.hist(
                lengths,
                bins=edges,
                weights=weights,
                histtype="step" if k == "m0" else "stepfilled",
                color=plots.SERIES[i],
                alpha=1.0 if k == "m0" else 0.55,
                linewidth=1.4,
                label=labels[k],
            )
        for s in sorted(sizes):
            ax.axvline(s, color=plots.INK2, linewidth=0.8, linestyle=(0, (3, 3)))
        share = report["directions"][d]["m1"]["on_bucket_share"]
        ax.set_title(
            f"{d} ({'client → exit' if d == 'up' else 'exit → client'}) · Mode 1 packets on a "
            f"bucket size: {100 * share:.2f}%",
            color=plots.INK2,
            fontsize=9,
            loc="left",
        )
        ax.set_yscale("log")
        ax.set_ylabel("share of packets (log)")
        ax.grid(axis="y", color=plots.GRID, linewidth=0.8)
        ax.set_axisbelow(True)
        plots._style(ax)
    axes[-1].set_xlabel("TCP payload length per packet (bytes); dashed: bucket + 22 B")
    axes[0].legend(frameon=False, fontsize=8, loc="upper center")
    n = report["provenance"]["n_traces"]
    fig.suptitle(
        f"Phase 7 · packet sizes the observer sees, Mode 0 vs Mode 1\n"
        f"{n['m0']} m0 traces · {n['m1']} Mode 1 traces · buckets {report['buckets']} B",
        color=plots.INK,
        fontsize=11,
        x=0.01,
        ha="left",
    )
    fig.tight_layout()
    plots._badge(fig, report["provenance"]["label"])
    return plots._save(fig, path)
