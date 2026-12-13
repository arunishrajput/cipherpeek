"""Live end-to-end check (task 5.7) → results/phase5/live_e2e_<tag>.json + perf/live_latency.json.

Every monitored site is opened through the demo launcher (headed, `collector.demo.demo_visit`)
while a WebSocket client records the observer's stream. For each visit, the segments that started
between the browser launch and its close (observer clock, via the session's measured offset) are
the visit's; the first kept one is the page load, and its early and final predictions are compared
with the site the operator chose (the ground truth never reaches the observer).

Accuracy is small-n LIVE evidence and is reported as counts with n (EXPERIMENTS §3.5), never as a
headline accuracy. Latency is what the observer measured per inference (`latency_ms`: trigger →
prediction handed to the WebSocket), compared with NFR-1's target; `cutoff_lag_ms` (how long after
the silence deadline the cut happened) is reported beside it, not inside it.
"""

import json
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from websockets.sync.client import ClientConnection, connect

from cipherpeek.collector.apis import InfraError
from cipherpeek.collector.config import CollectorConfig, Site, SitesConfig
from cipherpeek.collector.demo import DemoVisit, demo_visit
from cipherpeek.collector.run import open_session
from cipherpeek.common.paths import data_dir, results_dir
from cipherpeek.common.provenance import git_sha, utc_now, write_json
from cipherpeek.eval.config import LiveE2EConfig
from cipherpeek.eval.harness import LIVE, rel
from cipherpeek.models import registry
from cipherpeek.models.train import library_versions

STAGES = ("early", "final")


class WsRecorder:
    """Records the observer's WebSocket messages (except packet batches) with host arrival time."""

    def __init__(self, url: str, ready_timeout_s: float = 10.0) -> None:
        self.url = url
        self.ready_timeout_s = ready_timeout_s
        self.msgs: list[tuple[float, dict[str, Any]]] = []
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self._ws: ClientConnection | None = None
        self._error: BaseException | None = None
        self._thread = threading.Thread(target=self._run, daemon=True)

    def __enter__(self) -> "WsRecorder":
        self._thread.start()
        if not self._ready.wait(self.ready_timeout_s):
            raise InfraError(f"no hello from {self.url}: {self._error!r}")
        return self

    def __exit__(self, *exc: object) -> None:
        if self._ws is not None:
            self._ws.close()
        self._thread.join(5)

    def _run(self) -> None:
        try:
            with connect(self.url, max_size=None, open_timeout=5) as ws:
                self._ws = ws
                for raw in ws:
                    msg = json.loads(raw)
                    if msg.get("type") == "packets":
                        continue
                    with self._lock:
                        self.msgs.append((time.time(), msg))
                    if msg.get("type") == "hello":
                        self._ready.set()
        except Exception as exc:  # closed by __exit__, or the observer went away
            self._error = exc

    def since(self, i: int) -> list[tuple[float, dict[str, Any]]]:
        with self._lock:
            return list(self.msgs[i:])

    def __len__(self) -> int:
        with self._lock:
            return len(self.msgs)


@dataclass
class SegmentView:
    seg_id: int
    start_t: float  # observer clock
    end: dict[str, Any] | None = None
    preds: dict[str, dict[str, Any]] = field(default_factory=dict)


def visit_segments(
    msgs: list[tuple[float, dict[str, Any]]], lo_obs: float, hi_obs: float
) -> list[SegmentView]:
    """Live segments that started in [lo_obs, hi_obs] (observer clock), with their end message
    and predictions, in seg id order."""
    segs: dict[int, SegmentView] = {}
    for _, m in msgs:
        if m.get("source") != "live":
            continue
        kind = m.get("type")
        if kind == "segment_start" and lo_obs <= m["t"] <= hi_obs:
            segs[m["seg_id"]] = SegmentView(m["seg_id"], m["t"])
        elif kind == "segment_end" and m["seg_id"] in segs:
            segs[m["seg_id"]].end = m
        elif kind == "prediction" and m["seg_id"] in segs:
            segs[m["seg_id"]].preds[m["stage"]] = m
    return [segs[k] for k in sorted(segs)]


def prediction_row(msg: dict[str, Any] | None, truth: str) -> dict[str, Any] | None:
    if msg is None:
        return None
    labels = [g["label"] for g in msg["top3"]]
    return {
        "top3": labels,
        "p": [g["p"] for g in msg["top3"]],
        "p_unmonitored": msg["p_unmonitored"],
        "unknown": msg["unknown"],
        "correct": (not msg["unknown"]) and labels[0] == truth,
        "top1_match": labels[0] == truth,
        "in_top3": truth in labels,
        "n_packets": msg["n_packets"],
        "latency_ms": msg["latency_ms"],
        "cutoff_lag_ms": msg.get("cutoff_lag_ms"),
        "model_id": msg["model_id"],
    }


def visit_row(site_id: str, v: DemoVisit, segs: list[SegmentView]) -> dict[str, Any]:
    kept = [s for s in segs if s.end is not None and s.end["kept"]]
    main = kept[0] if kept else None
    return {
        "site_id": site_id,
        "nav_error": v.nav_error,
        "http_status": v.http_status,
        "page_load_ms": v.page_load_ms,
        "load_event_s": v.load_event_s,
        "segment_closed_before_close": v.segment_closed,
        "segment": None
        if main is None or main.end is None
        else {
            k: main.end[k]
            for k in ("n_packets", "bytes_out", "bytes_in", "duration_s", "end_reason", "cap_hit")
        },
        "early": prediction_row(main.preds.get("early") if main else None, site_id),
        "final": prediction_row(main.preds.get("final") if main else None, site_id),
        "extra_kept_segments": max(0, len(kept) - 1),
        "discarded_segments": sum(1 for s in segs if s.end is not None and not s.end["kept"]),
        "all_predictions": [p for s in segs for p in s.preds.values()],
    }


def counts(rows: list[dict[str, Any]], stage: str) -> dict[str, int]:
    preds = [r[stage] for r in rows]
    have = [p for p in preds if p is not None]
    return {
        "n": len(rows),
        "correct": sum(p["correct"] for p in have),
        "wrong_site": sum((not p["unknown"]) and not p["correct"] for p in have),
        "unknown": sum(p["unknown"] for p in have),
        "missing": len(preds) - len(have),
        "top1_match": sum(p["top1_match"] for p in have),
        "in_top3": sum(p["in_top3"] for p in have),
    }


def _stats(values: list[float]) -> dict[str, float | int] | None:
    if not values:
        return None
    a = np.asarray(values, dtype=np.float64)
    return {
        "n": len(values),
        "p50": float(np.percentile(a, 50)),
        "p95": float(np.percentile(a, 95)),
        "max": float(a.max()),
        "mean": float(a.mean()),
    }


def latency_report(rows: list[dict[str, Any]], target_ms: float) -> dict[str, Any]:
    preds = [p for r in rows for p in r["all_predictions"]]
    stages = {s: _stats([p["latency_ms"] for p in preds if p["stage"] == s]) for s in STAGES}
    lags = [p["cutoff_lag_ms"] for p in preds if p.get("cutoff_lag_ms") is not None]
    return {
        "target_ms": target_ms,
        "stages": stages,
        "all": _stats([p["latency_ms"] for p in preds]),
        "p95_within_target": {
            s: (None if st is None else st["p95"] < target_ms) for s, st in stages.items()
        },
        "cutoff_lag_ms": _stats(lags),
    }


def run(
    ecfg: LiveE2EConfig,
    cfg: CollectorConfig,
    sites: SitesConfig,
    env: str,
    out: Path | None = None,
    latency_out: Path | None = None,
    ws_url: str | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    out = out or results_dir() / "phase5" / f"live_e2e_{ecfg.model.mode_tag}.json"
    latency_out = latency_out or results_dir() / "perf" / "live_latency.json"
    ws_url = ws_url or cfg.endpoints.observer_api.replace("http", "ws", 1) + "/ws/events"
    m = ecfg.model
    monitored: list[Site] = sites.by_kind("monitored")
    rows: list[dict[str, Any]] = []
    with open_session(cfg, sites, data_dir(), headless=False) as s:
        active = s.apis.set_model(m.mode_tag, m.attacker, m.algo)
        status = s.apis.observer_status()
        chromium = s.chromium_version
        with WsRecorder(ws_url) as ws:
            for site in monitored:
                for _ in range(ecfg.visits):
                    n0 = len(ws)
                    v = demo_visit(s.launcher, s.apis, cfg, s.seg, site.url, site.id)
                    lo = v.t_launch + s.clock_offset_s - cfg.visit.launch_tolerance_s
                    hi = v.t_close + s.clock_offset_s
                    deadline = time.time() + ecfg.wait_final_s
                    while True:
                        segs = visit_segments(ws.since(n0), lo, hi)
                        kept = [x for x in segs if x.end is not None and x.end["kept"]]
                        if (kept and "final" in kept[0].preds) or time.time() >= deadline:
                            break
                        time.sleep(0.1)
                    row = visit_row(site.id, v, segs)
                    rows.append(row)
                    fin = row["final"]
                    print(
                        f"{site.id}: final "
                        + (
                            "missing"
                            if fin is None
                            else ("UNKNOWN" if fin["unknown"] else fin["top3"][0])
                            + f" ({fin['latency_ms']:.1f} ms)"
                        ),
                        flush=True,
                    )
    metas = {k: registry.read_meta(active[k], root) for k in STAGES}
    provenance = {
        "experiment": "live_e2e",
        "label": LIVE,
        "created_at": utc_now(),
        "git_sha": git_sha(),
        "env": env,
        "tunnel_mode": 0,
        "chromium_version": chromium,
        "browser": "headed (the demo launcher)",
        "versions": {
            "feature": metas["final"]["versions"]["feature"],
            "segmenter": status["segmenter"]["version"],
            **library_versions(),
        },
        "model": {
            **{k: active[k] for k in ("mode_tag", "attacker", "algo")},
            **{
                k: {"model_id": active[k], "threshold": metas[k]["open_world"]["threshold"]}
                for k in STAGES
            },
        },
        "observer_runtime": status.get("runtime"),
    }
    report = {
        "provenance": provenance,
        "question": "Does the live pipeline name each monitored site from the encrypted tunnel "
        "alone, loaded once in the headed demo browser? (small n: counts, not a headline)",
        "scoring": "correct = not unknown and top-1 is the true site (the open-world rule at τ); "
        "top1_match ignores τ",
        "summary": {s: counts(rows, s) for s in STAGES},
        "extra_kept_segments": sum(r["extra_kept_segments"] for r in rows),
        "visits": [{k: v for k, v in r.items() if k != "all_predictions"} for r in rows],
    }
    write_json(out, report)
    lat = {
        "provenance": {**provenance, "experiment": "live_latency"},
        "what": "per live inference inside the observer: from the trigger (the early model's n-th "
        "packet processed, or the segment cutoff) to the prediction handed to the WebSocket "
        "(features + predict + top-3/unknown); excludes WebSocket delivery. cutoff_lag_ms: how "
        "long after the silence deadline (last packet + idle_gap_s) the segment was cut, which is "
        "the tick lag by design (ADR-004) and separate from the inference latency",
        "source_file": rel(out),
        **latency_report(rows, ecfg.latency_target_ms),
    }
    write_json(latency_out, lat)
    report["file"], report["latency_file"] = rel(out), rel(latency_out)
    report["latency"] = lat
    return report
