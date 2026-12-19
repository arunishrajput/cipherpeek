"""Quality & quarantine rules (DATASET.md §5): every reason fires on its condition, in order."""

import dataclasses

import pytest

from cipherpeek.collector.config import load_collector_config
from cipherpeek.collector.quality import REASONS, Observation, assess

Q = load_collector_config().quality
TOL = 0.25
GOOD = Observation(
    nav_error=None,
    http_status=200,
    final_host_ok=True,
    captcha=False,
    consent=False,
    state_at_close="done",
    record_state="done",
    n_packets=500,
    bytes_in=400_000,
    cap_hit=False,
    start_after_launch_s=0.4,
    end_after_load_s=0.3,
    skipped_short=0,
    idle_gap_s=2.5,
    reconnected=False,
    capture_drops=0,
)


def j(**changes):
    return assess(dataclasses.replace(GOOD, **changes), Q, TOL)


def test_a_clean_visit_is_ok() -> None:
    v = j()
    assert v.ok and v.reason is None and v.flags == ()


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"reconnected": True}, "tunnel_reconnect"),
        ({"capture_drops": 3}, "capture_drop"),
        ({"nav_error": "net::ERR_CONNECTION_RESET"}, "nav_error"),
        ({"nav_error": "timeout"}, "nav_error"),
        ({"http_status": 403}, "http_error"),
        ({"http_status": 503}, "http_error"),
        ({"captcha": True}, "captcha"),
        ({"consent": True}, "consent"),
        ({"final_host_ok": False}, "offsite_redirect"),
        ({"state_at_close": "recording"}, "close_in_trace"),
        ({"state_at_close": "armed"}, "no_segment"),
        ({"state_at_close": "timeout", "record_state": "timeout"}, "no_segment"),
        ({"record_state": "error"}, "no_segment"),
        ({"start_after_launch_s": -0.5}, "noise_start"),
        ({"skipped_short": 1}, "late_start"),
        ({"end_after_load_s": -3.0}, "cut_before_load"),
        ({"n_packets": Q.min_packets - 1}, "too_small"),
        ({"bytes_in": Q.min_bytes_in - 1}, "too_small"),
    ],
)
def test_each_rule(changes: dict, reason: str) -> None:
    v = j(**changes)
    assert not v.ok and v.reason == reason
    assert reason in REASONS


def test_small_tolerances_pass() -> None:
    assert j(start_after_launch_s=-TOL / 2).ok  # capture lag / clock offset around launch
    assert j(end_after_load_s=-2.6).ok  # last packet 2.6 s before load: segment closed after it
    assert j(http_status=None).ok  # same-document navigations have no response
    assert j(http_status=399).ok


def test_first_failing_rule_names_the_reason() -> None:
    v = j(reconnected=True, nav_error="timeout", n_packets=1)
    assert v.reason == "tunnel_reconnect"
    assert j(nav_error="timeout", captcha=True).reason == "nav_error"
    assert j(captcha=True, final_host_ok=False).reason == "captcha"


def test_cap_hit_policy() -> None:
    kept = j(cap_hit=True)
    assert kept.ok and kept.flags == ("cap_hit",)
    q = Q.model_copy(update={"cap_hit_policy": "quarantine"})
    v = assess(dataclasses.replace(GOOD, cap_hit=True), q, TOL)
    assert v.reason == "cap_hit" and v.flags == ("cap_hit",)


def test_consent_policy() -> None:
    q = Q.model_copy(update={"quarantine_consent": False})
    assert assess(dataclasses.replace(GOOD, consent=True), q, TOL).ok
