"""One visit (ARCHITECTURE §11, DATASET.md §2):

  wait for observer idle → arm recording → launch a fresh browser → navigate → load event →
  dwell until the trace's recording has finished (adaptive) → close → fetch the result

The dwell is adaptive: the browser stays open after the load event until the observer reports the
recording finished (the segmenter's idle gap after the page's last packet), at least `dwell_min_s`
after load and at most `dwell_max_s` after navigation. So the browser-close burst never joins a
trace. Page metadata (HTTP status, final-host match, Navigation Timing load time, captcha/consent
heuristics) is kept for quality checks and TO only: booleans and timings, no page content.
"""

import re
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeout

from cipherpeek.collector.apis import (
    FINAL_STATES,
    Apis,
    ArmConflict,
    ModeMismatch,
    counter_delta,
    snapshot,
)
from cipherpeek.collector.browser import Launcher
from cipherpeek.collector.config import CollectorConfig, Site
from cipherpeek.collector.quality import Observation
from cipherpeek.common.tracestore import TracePath, trace_path

PAGE_META_JS = """([titlePatterns, captchaSel, consentSel]) => {
  const title = document.title || "";
  const visible = (el) => {
    const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && s.display !== "none";
  };
  const any = (sels, needVisible) => sels.some((sel) => {
    try { return [...document.querySelectorAll(sel)].some((e) => !needVisible || visible(e)); }
    catch (e) { return false; }
  });
  const nav = performance.getEntriesByType("navigation")[0];
  return {
    captcha: titlePatterns.some((p) => new RegExp(p, "i").test(title)) || any(captchaSel, false),
    consent: any(consentSel, true),
    page_load_ms: nav && nav.loadEventEnd > 0 ? nav.loadEventEnd - nav.startTime : null,
  };
}"""
NET_ERROR = re.compile(r"net::ERR_[A-Z0-9_]+")


def new_trace_id() -> str:
    """Opaque and single-use: carries no site, time or order information."""
    return uuid.uuid4().hex


def nav_error_code(exc: Exception) -> str:
    """A short code only (never the message, which contains the URL)."""
    if isinstance(exc, PlaywrightTimeout):
        return "timeout"
    m = NET_ERROR.search(str(exc))
    return m.group(0) if m else "navigation_error"


def clock_offset(apis: Apis, samples: int = 9) -> tuple[float, float]:
    """(observer clock - host clock, round trip) from the lowest-RTT /status sample."""
    best: tuple[float, float] | None = None
    for _ in range(samples):
        h0 = time.time()
        now = float(apis.observer_status()["now"])
        h1 = time.time()
        if best is None or h1 - h0 < best[1]:
            best = (now - (h0 + h1) / 2, h1 - h0)
    assert best is not None
    return best


@dataclass
class Segmenter:
    """The live segmenter's parameters, read from the observer (its config is the only source)."""

    version: str
    idle_gap_s: float

    @classmethod
    def from_status(cls, status: dict[str, Any]) -> "Segmenter":
        seg = status["segmenter"]
        return cls(seg["version"], float(seg["idle_gap_s"]))


@dataclass
class VisitOutcome:
    trace: TracePath
    site_id: str
    nav_error: str | None
    http_status: int | None
    final_host_ok: bool | None
    page_load_ms: float | None
    captcha: bool | None
    consent: bool | None
    t_launch: float  # host clock
    t_nav: float
    t_load: float | None
    t_close: float
    t_done: float
    state_at_close: str
    record: dict[str, Any]  # the observer's final answer for this trace id
    chromium_version: str
    tunnel_counters: dict[str, int]
    reconnected: bool
    capture_drops: int
    clock_offset_s: float  # observer = host + offset
    shaping_delay_ms: float | None = None  # both ends' shaping delay over the visit (P7+)
    shaping_held: int | None = None  # frames both ends held back over the visit (P9)
    mode2: dict[str, Any] | None = None  # Mode 2: the load as each end played it (P9)

    def observation(self, idle_gap_s: float) -> Observation:
        rec = self.record
        started = rec.get("started_at")
        start_host = started - self.clock_offset_s if started is not None else None
        end_host = start_host + rec["duration_s"] if start_host is not None else None
        return Observation(
            nav_error=self.nav_error,
            http_status=self.http_status,
            final_host_ok=self.final_host_ok,
            captcha=self.captcha,
            consent=self.consent,
            state_at_close=self.state_at_close,
            record_state=rec["state"],
            n_packets=int(rec.get("n_packets") or 0),
            bytes_in=int(rec.get("bytes_in") or 0),
            cap_hit=bool(rec.get("cap_hit")),
            start_after_launch_s=None if start_host is None else start_host - self.t_launch,
            end_after_load_s=(
                None if end_host is None or self.t_load is None else end_host - self.t_load
            ),
            skipped_short=int(rec.get("skipped_short") or 0),
            idle_gap_s=idle_gap_s,
            reconnected=self.reconnected,
            capture_drops=self.capture_drops,
        )


def run_visit(
    launcher: Launcher,
    apis: Apis,
    cfg: CollectorConfig,
    seg: Segmenter,
    site: Site,
    env: str,
    mode_tag: str,
    round_id: str,
    clock_offset_s: float,
    expected_mode: int,
) -> VisitOutcome:
    """One attempt. Raises InfraError (from apis) when the stack, not the site, is the problem."""
    v = cfg.visit
    tp = trace_path(env, mode_tag, round_id, new_trace_id())
    apis.wait_idle(
        seg.idle_gap_s + v.idle_margin_s, v.idle_confirm_s, v.idle_wait_max_s, v.poll_interval_s
    )
    before = snapshot(apis)
    if before["mode"] != expected_mode or not before["synced"]:
        raise ModeMismatch(
            f"tunnel is in mode {before['mode']} (synced {before['synced']}), "
            f"expected {expected_mode}"
        )
    try:
        apis.arm(tp.trace_id, str(tp.rel_path), v.record_start_timeout_s)
    except ArmConflict:
        apis.wait_no_active_recording(v.record_finish_timeout_s + v.record_start_timeout_s, 0.5)
        apis.arm(tp.trace_id, str(tp.rel_path), v.record_start_timeout_s)

    nav_error = http_status = final_ok = page_load_ms = captcha = consent = None
    t_load = None
    t_launch = time.time()
    with launcher.launch() as ctx:
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        chromium = ctx.browser.version if ctx.browser else "unknown"
        t_nav = time.time()
        try:
            resp = page.goto(site.url, wait_until="load", timeout=v.nav_timeout_s * 1000)
            t_load = time.time()
            http_status = resp.status if resp else None
        except PlaywrightError as exc:
            nav_error = nav_error_code(exc)
        if nav_error is None:
            final_ok = site.final_host_ok(page.url)
            try:
                meta = page.evaluate(
                    PAGE_META_JS,
                    [
                        list(cfg.quality.captcha_title_patterns),
                        list(cfg.quality.captcha_selectors),
                        list(cfg.quality.consent_selectors),
                    ],
                )
                captcha, consent = bool(meta["captcha"]), bool(meta["consent"])
                page_load_ms = meta["page_load_ms"]
            except PlaywrightError:
                pass  # the page navigated away mid-check; booleans stay unknown
            state = _dwell(
                apis, tp.trace_id, t_nav, t_load, v.dwell_min_s, v.dwell_max_s, v.poll_interval_s
            )
        else:
            state = apis.record(tp.trace_id)["state"]
        t_close = time.time()
    rec = apis.wait_record(tp.trace_id, v.record_finish_timeout_s, v.poll_interval_s)
    t_done = time.time()
    after = snapshot(apis)
    return VisitOutcome(
        trace=tp,
        site_id=site.id,
        nav_error=nav_error,
        http_status=http_status,
        final_host_ok=final_ok,
        page_load_ms=page_load_ms,
        captcha=captcha,
        consent=consent,
        t_launch=t_launch,
        t_nav=t_nav,
        t_load=t_load,
        t_close=t_close,
        t_done=t_done,
        state_at_close=state,
        record=rec,
        chromium_version=chromium,
        tunnel_counters=counter_delta(before, after),
        reconnected=after["connects"] != before["connects"],
        capture_drops=after["queue_drops"] - before["queue_drops"],
        clock_offset_s=clock_offset_s,
        shaping_delay_ms=round(after["delay_ms"] - before["delay_ms"], 3),
        shaping_held=after["held"] - before["held"],
        mode2=after["mode2"],
    )


def _dwell(
    apis: Apis,
    trace_id: str,
    t_nav: float,
    t_load: float | None,
    dwell_min_s: float,
    dwell_max_s: float,
    poll_s: float,
) -> str:
    """Keep the page open until the recording finished (or the bounds); return its state."""
    earliest = (t_load or t_nav) + dwell_min_s
    latest = t_nav + dwell_max_s
    state = apis.record(trace_id)["state"]
    while time.time() < latest:
        if time.time() >= earliest and state in (*FINAL_STATES, "writing"):
            break
        time.sleep(poll_s)
        state = apis.record(trace_id)["state"]
    return state


def place_trace(data: Path, outcome: VisitOutcome, ok: bool) -> Path | None:
    """Leave an OK trace where the observer wrote it; move a rejected one to quarantine/."""
    src = data / outcome.trace.rel_path
    if not src.exists():
        return None
    if ok:
        return src
    q = outcome.trace
    dst = data / trace_path(q.env, q.mode_tag, q.round_id, q.trace_id, area="quarantine").rel_path
    dst.parent.mkdir(parents=True, exist_ok=True)
    src.replace(dst)
    return dst
