"""Task 6.1: the console's pure aggregation pieces and the hub (batching, thinning, rate limiting,
ground-truth binding, gauges, disconnected states)."""

import asyncio

import pytest
from hypothesis import given
from hypothesis import strategies as st

from cipherpeek.console.config import load_console_config
from cipherpeek.console.hub import Hub
from cipherpeek.console.stream import (
    AFTER_KIND,
    PacketBatcher,
    PacketHistory,
    PageLoadBaseline,
    Truth,
    TruthBinder,
    attacker_mode_tag,
    bo_live,
    delay_live,
    delay_mean_live,
    thin,
    to_live,
    with_shaping_delay,
)

CFG = load_console_config()


def ev(n: int, t0: float = 0.0) -> list[list]:
    return [[t0 + i * 0.01, 1 if i % 3 == 0 else -1, 100 + i] for i in range(n)]


# --- thinning / batching ---------------------------------------------------------------------


@given(st.integers(min_value=0, max_value=3000), st.integers(min_value=1, max_value=500))
def test_thin_keeps_order_and_counts(n: int, cap: int) -> None:
    events = ev(n)
    kept, left_out = thin(events, cap)
    assert len(kept) == min(n, cap)
    assert left_out == n - len(kept)
    times = [e[0] for e in kept]
    assert times == sorted(times)
    assert all(e in events for e in kept)
    if n <= cap:
        assert kept == events


def test_batcher_flushes_everything_since_the_last_flush() -> None:
    b = PacketBatcher(max_events=1000)
    assert b.flush() is None
    b.add("live", ev(3))
    b.add("live", ev(2, 1.0))
    msg = b.flush()
    assert msg == {"type": "packets", "source": "live", "events": ev(3) + ev(2, 1.0), "thinned": 0}
    assert b.flush() is None


def test_batcher_thins_a_flood_and_says_so() -> None:
    b = PacketBatcher(max_events=100)
    b.add("replay", ev(1000))
    msg = b.flush()
    assert len(msg["events"]) == 100 and msg["thinned"] == 900
    assert b.thinned_total == 900


def test_history_keeps_the_window_and_clears_on_source_switch() -> None:
    h = PacketHistory(window_s=1.0)
    h.add("live", [[0.0, 1, 10], [0.5, -1, 20], [1.6, 1, 30], [2.0, -1, 40]])
    assert h.events(100)[0] == [[1.6, 1, 30], [2.0, -1, 40]]
    h.add("replay", [[0.1, 1, 5]])
    assert h.events(100)[0] == [[0.1, 1, 5]] and h.source == "replay"


# --- ground truth ----------------------------------------------------------------------------

PY = Truth("python", "monitored", "visit", "v1")


def test_truth_binds_to_the_next_segment_only() -> None:
    b = TruthBinder(keep=10)
    b.expect(PY)
    assert b.on_segment_start(7) == PY
    later = b.on_segment_start(8)  # never the page truth again; while the visit runs it is
    assert later != PY and later.kind == AFTER_KIND  # that browser's after-load traffic (P7)
    assert b.get(7) == PY


def test_discarded_segment_hands_the_truth_to_the_next_one_while_active() -> None:
    b = TruthBinder(keep=10)
    b.expect(PY)
    b.on_segment_start(3)
    b.on_segment_end(3, kept=False)  # too short: the page load is still to come
    assert b.on_segment_start(4) == PY
    b.finish("v1")
    b.on_segment_end(4, kept=False)
    assert b.on_segment_start(5) is None  # the visit is over: never lands on later traffic


def test_finished_visit_without_a_segment_leaves_nothing_pending() -> None:
    b = TruthBinder(keep=10)
    b.expect(PY)
    b.finish("v1")
    assert b.on_segment_start(1) is None


def test_the_demo_browsers_traffic_after_its_page_load_is_tagged_after() -> None:
    b = TruthBinder(keep=16)
    page = Truth("github", "monitored", "visit", "v1")
    b.expect(page)
    assert b.on_segment_start(1, now=10.0) == page  # the page load
    late = b.on_segment_start(2, now=13.0)  # the site's late requests, before the close
    assert late is not None and late.kind == AFTER_KIND and late.ref == "v1"
    b.expect_close(Truth("github", AFTER_KIND, "visit", "v1"), until=17.0)
    assert b.on_segment_start(3, now=14.2).kind == AFTER_KIND  # the close burst
    b.finish("v1")
    assert b.on_segment_start(4, now=16.0).kind == AFTER_KIND  # still inside the window
    assert b.on_segment_start(5, now=18.0) is None  # expired: not this visit's any more
    assert b.on_segment_start(6, now=18.5) is None
    b.on_segment_end(3, kept=False)
    assert b.pending is None  # an after-truth is never re-pended as a page load


def test_after_tagging_never_takes_the_page_load_itself() -> None:
    b = TruthBinder(keep=16)
    page = Truth("rust", "monitored", "visit", "v1")
    b.expect(page)
    assert b.on_segment_start(1, now=1.0) == page  # a short fragment first...
    b.on_segment_end(1, kept=False)
    assert b.on_segment_start(2, now=1.5) == page  # ...the load still gets the page truth
    b.expect(Truth("go", "monitored", "visit", "v2"))  # a new visit drops the old marker
    assert b.on_segment_start(3, now=20.0).label == "go"
    # a visit that fails before `closing` leaves nothing armed
    b.expect(Truth("arxiv", "monitored", "visit", "v3"))
    b.finish("v3")
    assert b.on_segment_start(4, now=30.0) is None
    # replayed traces never arm it
    b.expect(Truth("python", "monitored", "replay", "t1"))
    assert b.on_segment_start(5, now=40.0).via == "replay"
    assert b.on_segment_start(6, now=40.5) is None


def test_traffic_before_the_navigation_is_never_the_page_load() -> None:
    # P11 dry run: the previous browser's 45 stream closes reached the tunnel only as the next
    # visit's browser started (83 packets, kept); bound at launch, that burst took wikipedia's
    # truth (UNKNOWN shown as its verdict) and the real load was tagged `after`.
    b = TruthBinder(keep=16)
    wiki = Truth("wikipedia", "monitored", "visit", "v2")
    b.expect_launch(wiki)
    burst = b.on_segment_start(1, now=48.06)
    assert burst is not None and burst.kind == AFTER_KIND and burst.ref == "v2"
    b.on_segment_end(1, kept=True)
    b.expect(wiki)  # the browser navigates now
    assert b.on_segment_start(2, now=52.97) == wiki  # the page load gets the truth
    # a discarded pre-navigation fragment never hands a page truth on
    b.expect_launch(Truth("go", "monitored", "visit", "v3"))
    b.on_segment_start(3, now=60.0)
    b.on_segment_end(3, kept=False)
    assert b.pending is None
    # a launch that fails before navigating leaves nothing armed once finished
    b.finish("v3")
    assert b.on_segment_start(4, now=61.0) is None


def test_a_long_after_window_never_takes_the_next_visits_page_load() -> None:
    # The window may outlast the quiet wait before the next visit (P11: 10 s), because the
    # next visit re-arms the binder at its launch and binds its own page at its navigation.
    b = TruthBinder(keep=16)
    b.expect_launch(PY)
    b.expect(PY)
    assert b.on_segment_start(1, now=1.0) == PY
    b.expect_close(Truth("python", AFTER_KIND, "visit", "v1"), until=14.0)
    b.finish("v1")
    assert b.on_segment_start(2, now=7.0).ref == "v1"  # stray traffic 6 s after: still `after`
    go = Truth("go", "monitored", "visit", "v2")
    b.expect_launch(go)
    assert b.on_segment_start(3, now=8.0) == Truth("go", AFTER_KIND, "visit", "v2")
    b.expect(go)
    assert b.on_segment_start(4, now=9.0) == go  # inside v1's window, yet v2's page load


def test_binder_forgets_old_segments() -> None:
    b = TruthBinder(keep=2)
    for seg in range(4):
        b.expect(Truth("go", "monitored", "replay", f"t{seg}"))
        b.on_segment_start(seg)
    assert b.get(0) is None and b.get(3) is not None


# --- gauges ----------------------------------------------------------------------------------

C0 = {"up_real": 100, "up_wire": 100, "down_real": 1000, "down_wire": 1000}


def test_bo_live_is_zero_without_shaping_and_counts_both_directions() -> None:
    after = {"up_real": 200, "up_wire": 200, "down_real": 3000, "down_wire": 3000}
    assert bo_live(C0, after) == 0.0
    padded = {"up_real": 200, "up_wire": 300, "down_real": 3000, "down_wire": 4100}
    assert bo_live(C0, padded) == pytest.approx((3300 - 2100) / 2100)  # Δwire 200 + 3100
    assert bo_live(C0, C0) is None


def test_to_live() -> None:
    assert to_live(1500.0, 1000.0) == pytest.approx(0.5)
    assert to_live(None, 1000.0) is None
    assert to_live(1500.0, None) is None


def test_attacker_mode_tag() -> None:
    assert attacker_mode_tag("baseline", "m1-0123abcd") == "m0"
    # defense-aware = retrained on exactly this mode and parameter set (EXPERIMENTS §5)
    assert attacker_mode_tag("aware", "m1-0123abcd") == "m1-0123abcd"
    with pytest.raises(ValueError):
        attacker_mode_tag("oracle", "m0")


def test_shaping_delay_sums_both_ends_and_is_unknown_without_the_exit() -> None:
    c = {"up_real": 1, "up_delay_ms": 2.5, "down_delay_ms": 0.0}
    before = with_shaping_delay(c, {"down_delay_ms": 1.0})
    assert before["shaping_delay_ms"] == 3.5 and before["up_real"] == 1
    after = with_shaping_delay({**c, "up_delay_ms": 4.0}, {"down_delay_ms": 3.0})
    assert delay_live(before, after) == 3.5
    assert delay_live(before, with_shaping_delay(c, None)) is None
    assert delay_live(None, after) is None
    assert delay_mean_live(before, after) is None  # no frame held (Modes 0 and 1)


def test_mean_shaping_hold_is_per_held_frame() -> None:
    c = {"up_delay_ms": 0.0, "up_held": 0}
    before = with_shaping_delay(c, {"down_delay_ms": 0.0, "down_held": 0})
    after = with_shaping_delay(
        {"up_delay_ms": 300.0, "up_held": 4}, {"down_delay_ms": 900.0, "down_held": 8}
    )
    assert after["shaping_held"] == 12
    assert delay_live(before, after) == 1200.0 and delay_mean_live(before, after) == 100.0


# --- hub -------------------------------------------------------------------------------------


def make_hub(lookup=None, baseline=None, now: list[float] | None = None) -> Hub:
    clock = now or [1000.0]
    return Hub(CFG, lookup or (lambda _tid: None), baseline, clock=lambda: clock[0])


def drain(client) -> list[dict]:
    out = []
    while not client.queue.empty():
        out.append(client.queue.get_nowait())
    return out


async def test_packets_are_flushed_before_the_event_that_follows() -> None:
    hub = make_hub()
    c = hub.add_client()
    hub.on_observer_message({"type": "hello", "source": "live", "segmenter_version": "x"})
    hub.on_observer_message({"type": "packets", "source": "live", "events": ev(5)})
    hub.on_observer_message({"type": "segment_start", "source": "live", "seg_id": 1, "t": 0.0})
    hub.on_observer_message({"type": "packets", "source": "live", "events": ev(2, 1.0)})
    hub.flush_packets()
    kinds = [m["type"] for m in drain(c)]
    assert kinds == ["hello", "packets", "segment_start", "packets"]


async def test_visit_truth_follows_its_segment_start_and_bo_to_are_computed() -> None:
    base = PageLoadBaseline("results/baselines/page_load_m0.json", {"python": 1000.0}, {})
    hub = make_hub(baseline=base)
    c = hub.add_client()
    hub.set_component(
        "client",
        {
            "mode": 0,
            "tunnel": {"state": "connected", "connects": 1},
            "streams": {"active": 0},
            "counters": C0,
        },
        None,
    )
    v = {"visit_id": "v1", "site_id": "python", "kind": "monitored", "t": 1.0}
    hub.on_visit_event({**v, "stage": "launching", "counters_before": C0})
    assert hub.visit_busy()
    hub.on_observer_message({"type": "segment_start", "source": "live", "seg_id": 8, "t": 1.5})
    hub.on_visit_event({**v, "stage": "navigating"})  # the truth binds from the navigation on
    hub.on_observer_message({"type": "segment_start", "source": "live", "seg_id": 9, "t": 2.0})
    msgs = drain(c)
    truth = [m for m in msgs if m["type"] == "truth"]
    assert truth[0]["seg_id"] == 8 and truth[0]["kind"] == AFTER_KIND  # before the navigation
    assert truth[1:] == [
        {
            "type": "truth",
            "source": "live",
            "seg_id": 9,
            "label": "python",
            "kind": "monitored",
            "via": "visit",
            "ref": "v1",
        }
    ]
    # BO is live while the visit runs (from the polled counters), frozen after it ends
    after = {"up_real": 300, "up_wire": 300, "down_real": 5000, "down_wire": 5000}
    hub.set_component("client", {**hub.components["client"].data, "counters": after}, None)
    assert hub.gauges()["bo"] == {**hub.gauges()["bo"], "value": 0.0, "live": True}
    assert hub.gauges()["to"]["shaping_delay_ms"] is None  # no exit reading: unknown, not 0
    hub.on_visit_event({**v, "stage": "done", "counters_after": after, "page_load_ms": 1250.0})
    g = hub.gauges()
    assert g["bo"]["value"] == 0.0 and g["bo"]["live"] is False
    assert g["to"]["value"] == pytest.approx(0.25) and g["to"]["baseline_ms"] == 1000.0
    assert g["to"]["mode"] == 0  # the tunnel mode when the visit launched
    assert "counters_before" not in hub.public_visit()
    assert not hub.visit_busy()


async def test_gauges_show_nothing_before_any_visit() -> None:
    g = make_hub().gauges()
    assert g["bo"]["value"] is None and g["to"]["value"] is None


async def test_replay_truth_is_joined_on_the_console_side() -> None:
    lookup = {"abc": Truth("rust", "monitored", "replay", "abc")}.get
    hub = make_hub(lookup=lookup)
    c = hub.add_client()
    hub.on_observer_message({"type": "source", "source": "replay", "kind": "replay"})
    hub.on_observer_message(
        {
            "type": "replay_item",
            "source": "replay",
            "item": 0,
            "n_items": 2,
            "loop": 0,
            "trace_id": "abc",
            "t": 4.0,
        }
    )
    hub.on_observer_message({"type": "segment_start", "source": "replay", "seg_id": 3, "t": 4.0})
    hub.on_observer_message(
        {
            "type": "replay_item",
            "source": "replay",
            "item": 1,
            "n_items": 2,
            "loop": 0,
            "trace_id": "unknown-id",
            "t": 9.0,
        }
    )
    hub.on_observer_message({"type": "segment_start", "source": "replay", "seg_id": 4, "t": 9.0})
    truths = [m for m in drain(c) if m["type"] == "truth"]
    assert [(m["seg_id"], m["label"], m["via"]) for m in truths] == [(3, "rust", "replay")]


async def test_source_switch_clears_history_and_truths() -> None:
    hub = make_hub()
    hub.on_observer_message({"type": "hello", "source": "live", "segmenter_version": "x"})
    hub.on_observer_message({"type": "packets", "source": "live", "events": ev(4)})
    hub.truths.expect(PY)
    hub.on_observer_message({"type": "source", "source": "replay", "kind": "replay"})
    snap = hub.snapshot()
    assert snap["packets"]["events"] == [] and snap["source"] == "replay"
    assert hub.truths.pending is None


async def test_slow_ui_client_loses_messages_not_the_hub() -> None:
    hub = make_hub()
    slow = hub.add_client()
    for i in range(CFG.stream.ui_client_queue_max + 25):
        hub.broadcast({"type": "status", "i": i})
    assert slow.queue.qsize() == CFG.stream.ui_client_queue_max
    assert slow.dropped == 25
    assert hub.status_message()["ui"]["dropped"] == 25


async def test_everything_down_gives_disconnected_states_not_errors() -> None:
    hub = make_hub()
    for name in ("client", "exit", "observer", "models"):
        hub.set_component(name, None, "unreachable")
    hub.on_observer_state(False, "connection refused")
    s = hub.status_message()
    assert s["client"] is None and s["exit"] is None and s["observer"] is None
    assert all(not h["ok"] for k, h in s["health"].items() if k != "browser")
    assert s["health"]["client"]["detail"] == "unreachable"
    snap = hub.snapshot()
    assert snap["observer_link"] == {"connected": False, "error": "connection refused"}


async def test_status_uses_the_replay_clock_while_replaying() -> None:
    hub = make_hub()
    hub.set_component(
        "observer",
        {
            "source": "replay",
            "capturing": True,
            "now": 1.8e9,
            "idle_s": None,
            "capture": None,
            "ws": {"dropped": 0},
            "segmenter": {"state": "open"},
            "replay": {
                "n_items": 3,
                "speed": 2.0,
                "loop": False,
                "running": True,
                "finished": False,
                "clock": 12.5,
                "current": {"item": 1},
            },
            "model": None,
            "predictions": None,
        },
        None,
    )
    obs = hub.status_message()["observer"]
    assert obs["clock"] == 12.5 and obs["clock_rate"] == 2.0 and obs["replay"]["item"] == 1


async def test_ui_client_queue_is_an_asyncio_queue() -> None:
    hub = make_hub()
    c = hub.add_client()
    hub.broadcast({"type": "x"})
    assert await asyncio.wait_for(c.queue.get(), 1) == {"type": "x"}
    hub.remove_client(c)
    assert not hub.clients


async def test_mode2_details_reach_the_operator_status_but_never_the_observer_panel() -> None:
    """Task 9.4: the template id is shown in the operator panel only."""
    hub = make_hub()
    mode2 = {
        "point": "K3-P2-D500-q1",
        "loads": 3,
        "queued_frames": 0,
        "current": {"load": 3, "template": "s2p0", "routed": "destination"},
    }
    hub.set_component(
        "client",
        {
            "mode": 2,
            "mode_tag": "m2-794bb4c0",
            "tunnel": {"state": "connected", "connects": 1},
            "streams": {"active": 0},
            "counters": C0,
            "mode2": mode2,
        },
        None,
    )
    hub.set_component(
        "exit",
        {"sessions": {"active": 1}, "streams": {"active": 0}, "counters": C0, "mode2": [mode2]},
        None,
    )
    hub.set_component(
        "observer",
        {"now": 1.0, "source": "live", "capturing": True, "segmenter": {}, "capture": {}},
        None,
    )
    st = hub.status_message()
    assert st["client"]["mode2"]["current"]["template"] == "s2p0"
    assert st["exit"]["mode2"]["current"]["template"] == "s2p0"
    observer_panel = repr(st["observer"])
    assert "s2p0" not in observer_panel and "template" not in observer_panel


def test_replay_truth_reports_collection_kinds_as_the_sites_kind(tmp_path) -> None:  # noqa: ANN001
    """P11 act playlists replay `overhead` traces (never trained on): the dashboard must judge
    them as the monitored site they are, not as a background site."""
    from collector_fakes import record

    from cipherpeek.collector.index import append
    from cipherpeek.collector.plan import Slot
    from cipherpeek.common.index import index_path
    from cipherpeek.console.labels import IndexTruth

    rows = [
        record(Slot("r01", "python", "monitored", 1), kind="overhead", mode_tag="overhead-m0"),
        record(Slot("r01", "isro", "unmonitored", 1)),
        record(Slot("r01", "newsite", "monitored", 1), kind="parity"),  # not in sites.yaml
    ]
    for r in rows:
        append(index_path(tmp_path), r)
    truth = IndexTruth(tmp_path, {"python": "monitored", "isro": "unmonitored"})
    assert truth(rows[0].trace_id).kind == "monitored"
    assert truth(rows[1].trace_id).kind == "unmonitored"
    assert truth(rows[2].trace_id).kind == "parity"  # unknown site: kept as indexed
    assert truth(rows[0].trace_id).label == "python"
    assert truth("nope") is None
