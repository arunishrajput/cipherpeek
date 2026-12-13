"""Phase 2 task 2.10: segmentation probe -> results/phase2/segmentation_probe.json.

Loads a few public landing pages through the tunnel with Playwright Chromium (fresh profile per
visit, collection-style flags), while recording the observer's WebSocket stream. Then it measures
what the segmenter parameters must cope with: inter-packet gaps within page loads, activity after
the load event, browser-close bursts, late stragglers, the share of zero-payload segments
(ADR-005), and how candidate (idle_gap_s, max_trace_s) settings would cut the recorded stream
(by running the shared segmenter itself over it).

Needs `make up` + internet. ~8 minutes. Raw data (3-column packet stream + visit marks) is kept in
data/probe/phase2/<run_id>/ (gitignored); re-analyse it with `--analyze data/probe/phase2/<run_id>`.

    uv run python scripts/segmentation_probe.py
"""

import argparse
import contextlib
import datetime as dt
import json
import random
import re
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import numpy as np
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright
from websockets.sync.client import connect as ws_connect

from cipherpeek.common.paths import data_dir, repo_root
from cipherpeek.common.schema import PacketEvent
from cipherpeek.common.tracestore import read_trace, write_events
from cipherpeek.observer.config import load_observer_config
from cipherpeek.observer.segmenter import (
    SegmentEnd,
    SegmenterConfig,
    run_segmenter,
    segmenter_version,
)
from cipherpeek.tunnel.config import load_tunnel_config

# Site ids are labels; URLs stay in this script and never enter the results JSON.
SITES = {
    "wikipedia": "https://www.wikipedia.org/",
    "python": "https://www.python.org/",
    "debian": "https://www.debian.org/",
    "rust-lang": "https://www.rust-lang.org/",
    "github": "https://github.com/",
}
ROUNDS = 3
SEED = 20261213
DWELL_S = 10.0  # long, so the page's own tail after `load` is visible before the browser closes
QUIET_S = 8.0  # verified silence before each visit and after each close: >> any candidate gap
QUIET_MAX_WAIT_S = 90.0  # stragglers may delay silence; give up waiting after this (recorded)
NAV_TIMEOUT_MS = 45_000
CLOSE_BURST_S = 1.0  # packets within this long after the browser closed = the close burst
WINDOW_SLACK_S = 0.25  # host<->observer clock offset uncertainty, applied to window edges
CANDIDATE_GAPS = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0]
CANDIDATE_MAX_TRACE = [15.0, 30.0, 60.0]
GAP_BINS = [0, 0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 1.5, 2.0, 3.0, 5.0, 10.0]

TUNNEL = load_tunnel_config()
OBS = load_observer_config()
OBSERVER = f"http://127.0.0.1:{OBS.service.port}"
WS_URL = f"ws://127.0.0.1:{OBS.service.port}/ws/events"
LAUNCH_ARGS = [  # DATASET.md §3 (flags only; prefs come with the Phase 3 launcher)
    f"--proxy-server=socks5://127.0.0.1:{TUNNEL.client.socks_port}",
    "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1",
    "--disable-quic",
    "--disable-background-networking",
    "--disable-component-update",
    "--disable-sync",
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-domain-reliability",
    "--no-pings",
    "--metrics-recording-only",
    "--disable-breakpad",
    "--disable-client-side-phishing-detection",
    "--dns-prefetch-disable",
    "--disable-features=OptimizationHints,MediaRouter,Translate,AutofillServerCommunication,"
    "InterestFeedContentSuggestions",
    "--disable-default-apps",
    "--disable-extensions",
    "--mute-audio",
]


# --- running the visits ----------------------------------------------------------------------


def status() -> dict[str, Any]:
    return httpx.get(f"{OBSERVER}/status", timeout=5).json()


def clock_offset(samples: int = 15) -> tuple[float, float]:
    """(observer clock - host clock, best round trip) from the lowest-RTT /status sample."""
    best: tuple[float, float] | None = None
    for _ in range(samples):
        h0 = time.time()
        now = status()["now"]
        h1 = time.time()
        if best is None or h1 - h0 < best[1]:
            best = (now - (h0 + h1) / 2, h1 - h0)
    assert best is not None
    return best


def wait_quiet(min_s: float, max_wait_s: float) -> bool:
    """True once the tunnel has been silent for min_s (checked twice, a drain margin apart)."""
    drain = OBS.service.tick_lag_s
    deadline = time.monotonic() + max_wait_s
    while time.monotonic() < deadline:
        first = httpx.get(f"{OBSERVER}/idle", timeout=5).json()["idle_s"]
        if first >= min_s:
            time.sleep(drain)
            if httpx.get(f"{OBSERVER}/idle", timeout=5).json()["idle_s"] >= first + drain * 0.8:
                return True
        time.sleep(0.2)
    return False


class WsRecorder:
    def __init__(self) -> None:
        self.messages: list[dict[str, Any]] = []
        self._stop, self._ready = threading.Event(), threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        with ws_connect(WS_URL, max_size=None) as ws:
            self.messages.append(json.loads(ws.recv(timeout=10)))
            self._ready.set()
            while not self._stop.is_set():
                with contextlib.suppress(TimeoutError):
                    self.messages.append(json.loads(ws.recv(timeout=0.2)))

    def __enter__(self) -> "WsRecorder":
        self._thread.start()
        if not self._ready.wait(15):
            raise RuntimeError("observer WebSocket did not say hello")
        return self

    def __exit__(self, *exc: object) -> None:
        time.sleep(0.5)
        self._stop.set()
        self._thread.join(5)


def counters() -> dict[str, int]:
    c = status()["capture"]
    return {k: c[k] for k in ("packets_out", "packets_in", "zero_len_out", "zero_len_in")}


def visit(p: Any, url: str) -> dict[str, Any]:
    marks: dict[str, Any] = {}
    with tempfile.TemporaryDirectory(prefix="cpk-probe-") as profile:
        marks["launch"] = time.time()
        ctx = p.chromium.launch_persistent_context(
            profile,
            channel="chromium",
            headless=True,
            args=LAUNCH_ARGS,
            service_workers="block",
            viewport={"width": 1366, "height": 768},
            locale="en-US",
            timezone_id="Asia/Kolkata",
        )
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            marks["nav"] = time.time()
            try:
                response = page.goto(url, wait_until="load", timeout=NAV_TIMEOUT_MS)
                marks["load"] = time.time()
                marks["http_status"] = response.status if response else None
                marks["error"] = None
            except PlaywrightError as exc:
                marks["load"] = None
                marks["http_status"] = None
                code = re.search(r"net::ERR_[A-Z_]+|Timeout", exc.message)
                marks["error"] = code.group(0) if code else "navigation_error"
            time.sleep(DWELL_S)
            marks["chromium"] = ctx.browser.version if ctx.browser else None
            marks["close"] = time.time()
        finally:
            ctx.close()
        marks["closed"] = time.time()
    return marks


def restart_observer() -> None:
    """Fresh observer, so its cumulative counters (pipeline lag max, drops) cover this run only."""
    compose = ["docker", "compose", "-f", str(repo_root() / "deploy" / "compose.yaml")]
    subprocess.run([*compose, "restart", "observer"], check=True, capture_output=True)
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        with contextlib.suppress(httpx.HTTPError):
            if httpx.get(f"{OBSERVER}/health", timeout=3).status_code == 200:
                return
        time.sleep(0.5)
    raise SystemExit("observer did not come back after restart")


def run(out_dir: Path, rounds: int, sites: list[str]) -> Path:
    restart_observer()
    if not status()["capturing"]:
        raise SystemExit("observer is not capturing: run `make up` first")
    rng = random.Random(SEED)
    plan = []
    for r in range(1, rounds + 1):
        order = list(sites)
        rng.shuffle(order)
        plan += [(r, site) for site in order]
    offset0, rtt0 = clock_offset()
    visits: list[dict[str, Any]] = []
    with WsRecorder() as ws, sync_playwright() as p:
        for i, (rnd, site) in enumerate(plan, 1):
            quiet_ok = wait_quiet(QUIET_S, QUIET_MAX_WAIT_S)
            before = counters()
            marks = visit(p, SITES[site])
            after_quiet_ok = wait_quiet(QUIET_S, QUIET_MAX_WAIT_S)
            after = counters()
            visits.append(
                {
                    "site": site,
                    "round": rnd,
                    "quiet_before_ok": quiet_ok,
                    "quiet_after_ok": after_quiet_ok,
                    "counters_delta": {k: after[k] - before[k] for k in before},
                    **marks,
                }
            )
            print(
                f"[{i:2d}/{len(plan)}] r{rnd} {site:10s} http={marks['http_status']} "
                f"err={marks['error']} load={(marks['load'] or marks['nav']) - marks['nav']:.2f}s",
                flush=True,
            )
    offset1, rtt1 = clock_offset()
    final = status()

    events = [
        PacketEvent(t, d, n)
        for m in ws.messages
        if m["type"] == "packets"
        for t, d, n in m["events"]
    ]
    live_ends = [m for m in ws.messages if m["type"] == "segment_end"]
    run_id = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
    run_dir = out_dir / run_id
    run_dir.mkdir(parents=True)
    write_events(run_dir / "stream.parquet", events)
    meta = {
        "run_id": run_id,
        "rounds": rounds,
        "sites": sorted(sites),
        "base_t": events[0].t,  # stream.parquet is relative to this (observer clock)
        "clock": {"offset_s": [offset0, offset1], "rtt_s": [rtt0, rtt1]},
        "visits": visits,
        "live_segment_ends": live_ends,
        "live_segmenter": OBS.segmenter.model_dump(),
        "live_segmenter_version": segmenter_version(OBS.segmenter),
        "pipeline_lag_s_max": final["pipeline_lag_s"]["max"],
        "queue_drops": final["capture"]["queue_drops"],
        "ws_dropped": final["ws"]["dropped"],
    }
    (run_dir / "marks.json").write_text(json.dumps(meta, indent=1))
    return run_dir


# --- analysis (pure: stream + marks -> summary) ------------------------------------------------


def dist(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"n": 0}
    a = np.asarray(values, dtype=float)
    q = np.percentile(a, [50, 90, 95, 99])
    return {
        "n": int(a.size),
        "min": float(a.min()),
        "p50": float(q[0]),
        "p90": float(q[1]),
        "p95": float(q[2]),
        "p99": float(q[3]),
        "max": float(a.max()),
    }


def histogram(values: list[float]) -> dict[str, int]:
    counts, edges = np.histogram(values, bins=[*GAP_BINS, np.inf])
    return {
        f"[{lo:g},{hi:g})": int(c) for lo, hi, c in zip(edges[:-1], edges[1:], counts, strict=True)
    }


def analyze(run_dir: Path) -> dict[str, Any]:
    meta = json.loads((run_dir / "marks.json").read_text())
    trace = read_trace(run_dir / "stream.parquet")
    base = meta["base_t"]
    events = [
        PacketEvent(base + float(t), int(d), int(n))
        for t, d, n in zip(trace["t"], trace["direction"], trace["length"], strict=True)
    ]
    t_all = np.array([e.t for e in events])
    offset = float(np.mean(meta["clock"]["offset_s"]))  # observer = host + offset
    visits = meta["visits"]
    obs = [
        {
            k: (v + offset if k in ("launch", "nav", "load", "close", "closed") and v else v)
            for k, v in vis.items()
        }
        for vis in visits
    ]
    edges = [v["launch"] - WINDOW_SLACK_S for v in obs] + [float("inf")]

    per_visit, pooled_gaps, pre_onload_gaps, tails, close_bursts, stragglers = (
        [],
        [],
        [],
        [],
        [],
        [],
    )
    for i, v in enumerate(obs):
        lo, hi = edges[i], edges[i + 1]
        win = [e for e in events if lo <= e.t < hi]
        load_pk = [e for e in win if e.t <= v["close"]]
        ts = np.array([e.t for e in load_pk])
        gaps = np.diff(ts).tolist() if ts.size > 1 else []
        pooled_gaps += gaps
        onload = v["load"] or v["close"]
        pre = np.diff(ts[ts <= onload]).tolist() if (ts <= onload).sum() > 1 else []
        pre_onload_gaps += pre
        after_load = ts[ts > onload]
        tail = float(after_load.max() - onload) if after_load.size else 0.0
        tails.append(tail)
        burst = [e for e in win if v["close"] < e.t <= v["closed"] + CLOSE_BURST_S]
        late = [e for e in win if e.t > v["closed"] + CLOSE_BURST_S]
        close_bursts.append(len(burst))
        stragglers.append([round(e.t - v["closed"], 3) for e in late])
        live = [
            {
                "kept": s["kept"],
                "n_packets": s["n_packets"],
                "duration_s": s["duration_s"],
                "end_reason": s["end_reason"],
                "cap_hit": s["cap_hit"],
                "start_after_nav_s": s["start_t"] - v["nav"],
                "end_after_close_s": s["start_t"] + s["duration_s"] - v["close"],
            }
            for s in meta["live_segment_ends"]
            if lo <= s["start_t"] < hi
        ]
        per_visit.append(
            {
                "site": v["site"],
                "round": v["round"],
                "http_status": v["http_status"],
                "error": v["error"],
                "load_event_s": (v["load"] - v["nav"]) if v["load"] else None,
                "first_packet_after_nav_s": float(ts[0] - v["nav"]) if ts.size else None,
                "packets_before_nav": int((ts < v["nav"]).sum()),
                "packets_until_close": len(load_pk),
                "bytes_in_until_close": sum(e.length for e in load_pk if e.direction < 0),
                "bytes_out_until_close": sum(e.length for e in load_pk if e.direction > 0),
                "max_gap_until_close_s": max(gaps) if gaps else None,
                "max_gap_before_load_event_s": max(pre) if pre else None,
                "top_gaps_until_close_s": sorted(gaps, reverse=True)[:3],
                "last_packet_after_load_event_s": tail,
                "close_burst_packets": len(burst),
                "straggler_delays_after_close_s": stragglers[-1],
                "quiet_before_ok": v["quiet_before_ok"],
                "quiet_after_ok": v["quiet_after_ok"],
                "counters_delta": v["counters_delta"],
                "live_segments": live,
            }
        )

    # Quiet periods: last packet of one visit's window -> first packet of the next.
    quiet = []
    for i in range(len(obs) - 1):
        prev = t_all[(t_all >= edges[i]) & (t_all < edges[i + 1])]
        nxt = t_all[(t_all >= edges[i + 1]) & (t_all < edges[i + 2])]
        if prev.size and nxt.size:
            quiet.append(float(nxt.min() - prev.max()))

    payload = sum(
        v["counters_delta"]["packets_out"] + v["counters_delta"]["packets_in"] for v in visits
    )
    zero = sum(
        v["counters_delta"]["zero_len_out"] + v["counters_delta"]["zero_len_in"] for v in visits
    )
    zero_out = sum(v["counters_delta"]["zero_len_out"] for v in visits)
    zero_in = sum(v["counters_delta"]["zero_len_in"] for v in visits)

    candidates = []
    end_t = float(t_all.max()) + 1000.0
    base_cfg = SegmenterConfig.model_validate(meta["live_segmenter"])
    for max_trace in CANDIDATE_MAX_TRACE:
        for gap in CANDIDATE_GAPS:
            cfg = base_cfg.model_copy(update={"idle_gap_s": gap, "max_trace_s": max_trace})
            ends = [n for n in run_segmenter(events, cfg, end_t) if isinstance(n, SegmentEnd)]
            tally = {
                "one_trace": 0,
                "split": 0,
                "missing": 0,
                "cap_hit": 0,
                "includes_close": 0,
                "extra_kept_after_close": 0,
            }
            coverage: list[float] = []
            end_after_load: list[float] = []
            for i, v in enumerate(obs):
                lo, hi = edges[i], edges[i + 1]
                kept = [n.segment for n in ends if n.kept and lo <= n.segment.start_t < hi]
                during = [s for s in kept if s.start_t <= v["close"]]
                after = [s for s in kept if s.start_t > v["close"]]
                tally["extra_kept_after_close"] += len(after)
                if not during:
                    tally["missing"] += 1
                    continue
                tally["one_trace" if len(during) == 1 else "split"] += 1
                main = during[0]
                tally["cap_hit"] += main.cap_hit
                tally["includes_close"] += main.start_t + main.duration_s > v["close"]
                in_load = sum(1 for e in events if lo <= e.t <= v["close"])
                coverage.append(main.n_packets / in_load if in_load else 0.0)
                if v["load"]:
                    end_after_load.append(main.start_t + main.duration_s - v["load"])
            candidates.append(
                {
                    "idle_gap_s": gap,
                    "max_trace_s": max_trace,
                    "segmenter_version": segmenter_version(cfg),
                    "visits": len(obs),
                    **tally,
                    "main_trace_share_of_packets_until_close": dist(coverage),
                    "main_trace_end_after_load_event_s": dist(end_after_load),
                }
            )

    sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=repo_root()
    ).stdout.strip()
    dirty = bool(
        subprocess.run(
            ["git", "status", "--porcelain"], capture_output=True, text=True, cwd=repo_root()
        ).stdout.strip()
    )
    return {
        "experiment": "phase2-segmentation-probe",
        "label": "LIVE",
        "created_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "git_sha": sha + ("-dirty" if dirty else ""),
        "run_id": meta["run_id"],
        "raw_data": f"data/probe/phase2/{meta['run_id']}/ (local only, gitignored)",
        "versions": {
            "live_segmenter_version": meta["live_segmenter_version"],
            "chromium": sorted({v["chromium"] for v in visits if v.get("chromium")}),
        },
        "protocol": {
            "sites": meta["sites"],
            "rounds": meta["rounds"],
            "seed": SEED,
            "dwell_after_load_s": DWELL_S,
            "quiet_before_and_after_s": QUIET_S,
            "close_burst_window_s": CLOSE_BURST_S,
            "fresh_profile_per_visit": True,
            "flags": "DATASET.md §3 flags (no prefs)",
            "live_segmenter": meta["live_segmenter"],
        },
        "health": {
            "clock_offset_s": meta["clock"]["offset_s"],
            "clock_rtt_s": meta["clock"]["rtt_s"],
            "pipeline_lag_s_max": meta["pipeline_lag_s_max"],
            "queue_drops_total": meta["queue_drops"],
            "ws_dropped_total": meta["ws_dropped"],
            "visits_ok": sum(
                1 for v in visits if v["error"] is None and (v["http_status"] or 0) < 400
            ),
            "visits": len(visits),
        },
        "gaps_within_loads_until_close_s": {
            **dist(pooled_gaps),
            "histogram": histogram(pooled_gaps),
        },
        "gaps_before_load_event_s": {
            **dist(pre_onload_gaps),
            "histogram": histogram(pre_onload_gaps),
        },
        "per_visit_max_gap_until_close_s": dist(
            [
                v["max_gap_until_close_s"]
                for v in per_visit
                if v["max_gap_until_close_s"] is not None
            ]
        ),
        "per_visit_max_gap_before_load_event_s": dist(
            [
                v["max_gap_before_load_event_s"]
                for v in per_visit
                if v["max_gap_before_load_event_s"] is not None
            ]
        ),
        "last_packet_after_load_event_s": dist(tails),
        "load_event_s": dist(
            [v["load_event_s"] for v in per_visit if v["load_event_s"] is not None]
        ),
        "quiet_periods_between_visits_s": {
            **dist(quiet),
            "note": "lower-bounded by the probe's own pacing (quiet_before_and_after_s)",
        },
        "close_burst_packets": dist(close_bursts),
        "stragglers": {
            "visits_with_stragglers": sum(1 for s in stragglers if s),
            "packets": sum(len(s) for s in stragglers),
            "delays_after_close_s": dist([d for s in stragglers for d in s]),
        },
        "zero_payload_segments": {
            "payload_packets": payload,
            "zero_payload_packets": zero,
            "zero_payload_share": zero / (zero + payload) if zero + payload else None,
            "zero_payload_out": zero_out,
            "zero_payload_in": zero_in,
            "note": "per-visit counter deltas, incl. close bursts, stragglers, keepalive probes",
        },
        "candidates": candidates,
        "per_visit": per_visit,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--analyze", type=Path, help="re-analyse a saved run directory")
    ap.add_argument("--rounds", type=int, default=ROUNDS)
    ap.add_argument("--sites", default=",".join(SITES), help="comma-separated site ids")
    ap.add_argument(
        "--out", type=Path, default=repo_root() / "results" / "phase2" / "segmentation_probe.json"
    )
    args = ap.parse_args()
    sites = args.sites.split(",")
    unknown = set(sites) - set(SITES)
    if unknown:
        raise SystemExit(f"unknown site ids: {sorted(unknown)}")
    run_dir = args.analyze or run(data_dir() / "probe" / "phase2", args.rounds, sites)
    result = analyze(run_dir)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    print(f"wrote {args.out} (raw data: {run_dir})")


if __name__ == "__main__":
    main()
