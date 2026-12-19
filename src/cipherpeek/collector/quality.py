"""Quality & quarantine rules (DATASET.md §5). Pure: one visit's observations in, a verdict out.

Rules run in a fixed order and the first failing one names the reason:

  tunnel_reconnect  the tunnel reconnected during the visit (the trace spans two connections)
  capture_drop      the observer's capture queue dropped packets during the visit
  nav_error         navigation timed out or failed (net::ERR_*)
  http_error        the main document's HTTP status is >= 400
  captcha           a bot challenge was detected (title / challenge selectors)
  consent           a consent wall was detected (if quality.quarantine_consent)
  offsite_redirect  the page ended on an unexpected host
  close_in_trace    the trace was still recording when the browser closed (close traffic joined)
  no_segment        no kept segment was recorded for the page itself
  noise_start       the trace started before the browser was launched (traffic from elsewhere)
  late_start        a fragment of the page load was discarded as a short segment before the trace
                    began (its start is missing: a mid-load gap >= idle_gap_s early in the load)
  cut_before_load   the segmenter closed the trace before the page's load event (long mid-load gap)
  too_small         fewer than min_packets packets or min_bytes_in downstream bytes
  cap_hit           max_trace_s / max_packets reached (only if cap_hit_policy is quarantine;
                    otherwise kept with the flag `cap_hit`)

Set by the run, not by `assess` (P9): `offline` = the exit could not open the page's connection
(net::ERR_SOCKS_CONNECTION_FAILED) and this Mac could not reach the site either: an internet
outage, not the site's fault. Such an attempt does not use up its slot (`plan.slot_states`) or
count toward blocking the site, and the run waits for the internet (`outage` in the config).
"""

from dataclasses import dataclass, field

from cipherpeek.collector.config import QualityConfig

REASONS = (
    "tunnel_reconnect",
    "capture_drop",
    "nav_error",
    "http_error",
    "captcha",
    "consent",
    "offsite_redirect",
    "close_in_trace",
    "no_segment",
    "noise_start",
    "late_start",
    "cut_before_load",
    "too_small",
    "cap_hit",
    "offline",
)
GOOD_AT_CLOSE = ("writing", "done")  # recorder states meaning "the page's trace already ended"


@dataclass(frozen=True)
class Observation:
    """What the rules see. Times are seconds relative to host-clock events (observer timestamps
    already converted with the measured clock offset)."""

    nav_error: str | None
    http_status: int | None
    final_host_ok: bool | None
    captcha: bool | None
    consent: bool | None
    state_at_close: str  # recorder state just before the browser closed
    record_state: str  # final recorder state
    n_packets: int
    bytes_in: int
    cap_hit: bool
    start_after_launch_s: float | None  # trace start - browser launch
    end_after_load_s: float | None  # trace's last packet - load event
    skipped_short: int  # short segments the recorder discarded while armed (before the trace)
    idle_gap_s: float  # the segmenter's idle gap (from the observer)
    reconnected: bool
    capture_drops: int


@dataclass(frozen=True)
class Verdict:
    status: str  # ok | quarantined
    reason: str | None
    flags: tuple[str, ...] = field(default=())

    @property
    def ok(self) -> bool:
        return self.status == "ok"


def assess(o: Observation, q: QualityConfig, launch_tolerance_s: float) -> Verdict:
    flags = ("cap_hit",) if o.cap_hit else ()

    def bad(reason: str) -> Verdict:
        return Verdict("quarantined", reason, flags)

    if o.reconnected:
        return bad("tunnel_reconnect")
    if o.capture_drops > 0:
        return bad("capture_drop")
    if o.nav_error is not None:
        return bad("nav_error")
    if o.http_status is not None and o.http_status >= 400:
        return bad("http_error")
    if o.captcha:
        return bad("captcha")
    if o.consent and q.quarantine_consent:
        return bad("consent")
    if o.final_host_ok is False:
        return bad("offsite_redirect")
    if o.state_at_close == "recording":
        return bad("close_in_trace")
    if o.state_at_close not in GOOD_AT_CLOSE or o.record_state != "done":
        return bad("no_segment")
    if o.start_after_launch_s is not None and o.start_after_launch_s < -launch_tolerance_s:
        return bad("noise_start")
    # No traffic precedes navigation, so a discarded fragment while armed was the page's own start.
    if o.skipped_short > 0:
        return bad("late_start")
    # The segmenter closes a trace idle_gap_s after its last packet; closing before the load
    # event means the page went quiet that long mid-load and its end is in a later segment.
    if o.end_after_load_s is not None and o.end_after_load_s + o.idle_gap_s < -launch_tolerance_s:
        return bad("cut_before_load")
    if o.n_packets < q.min_packets or o.bytes_in < q.min_bytes_in:
        return bad("too_small")
    if o.cap_hit and q.cap_hit_policy == "quarantine":
        return bad("cap_hit")
    return Verdict("ok", None, flags)
