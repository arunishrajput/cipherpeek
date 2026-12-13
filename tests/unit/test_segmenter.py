"""Task 2.4: the shared streaming segmenter. Worked examples for every rule, and the property that
the live machine (fed with arbitrary ticks) cuts exactly what `segment_batch` cuts."""

import itertools

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from cipherpeek.common.schema import IN, OUT, PacketEvent
from cipherpeek.observer.segmenter import (
    END_EOF,
    END_GAP,
    END_MAX_DURATION,
    END_MAX_PACKETS,
    SegmentEnd,
    Segmenter,
    SegmenterConfig,
    SegmentStart,
    State,
    run_segmenter,
    segment_batch,
    segmenter_version,
)

CFG = SegmenterConfig(idle_gap_s=1.0, max_trace_s=5.0, max_packets=10, min_packets=3)


def burst(t0: float, n: int, step: float = 0.1, direction: int = IN) -> list[PacketEvent]:
    return [PacketEvent(t0 + i * step, direction, 100 + i) for i in range(n)]


def ends(notices: list) -> list[SegmentEnd]:
    return [n for n in notices if isinstance(n, SegmentEnd)]


def test_two_loads_separated_by_a_gap() -> None:
    a, b = burst(0.0, 5), burst(10.0, 4)
    segs = segment_batch(a + b, CFG)
    assert [s.events for s in segs] == [tuple(a), tuple(b)]
    assert [s.end_reason for s in segs] == [END_GAP, END_EOF]
    assert not any(s.cap_hit for s in segs)
    assert segs[0].seg_id == 0 and segs[1].seg_id == 1


def test_gap_exactly_idle_gap_splits_and_just_below_does_not() -> None:
    a = burst(0.0, 4)
    last = a[-1].t
    exact = burst(last + CFG.idle_gap_s, 4)
    assert len(segment_batch(a + exact, CFG)) == 2
    below = burst(last + CFG.idle_gap_s * 0.999, 4)
    assert len(segment_batch(a + below, CFG)) == 1


def test_first_packet_starts_a_segment() -> None:
    notices = run_segmenter(burst(5.0, 3), CFG)
    assert notices[0] == SegmentStart(0, 5.0)


def test_max_packets_cap_then_wait_for_gap() -> None:
    long_burst = burst(0.0, 15)  # 15 packets, no gap
    after = burst(long_burst[-1].t + 2.0, 4)
    notices = run_segmenter(long_burst + after, CFG)
    segs = [e.segment for e in ends(notices)]
    assert segs[0].n_packets == CFG.max_packets
    assert segs[0].events == tuple(long_burst[: CFG.max_packets])
    assert segs[0].cap_hit and segs[0].end_reason == END_MAX_PACKETS
    # The 5 packets after the cap belong to no segment; the next one starts after a real gap.
    assert segs[1].events == tuple(after)
    assert not segs[1].cap_hit


def test_max_duration_cap_excludes_packets_at_or_after_the_cap() -> None:
    cfg = CFG.model_copy(update={"max_packets": 1000})
    trickle = burst(0.0, 80, step=0.1)  # 0.0 .. 7.9 s, never a gap
    segs = segment_batch(trickle, cfg)
    assert len(segs) == 1
    assert segs[0].cap_hit and segs[0].end_reason == END_MAX_DURATION
    assert all(e.t < cfg.max_trace_s for e in segs[0].events)
    assert segs[0].events[-1].t == pytest.approx(4.9)


def test_short_segments_are_discarded() -> None:
    stragglers = burst(0.0, 2) + burst(5.0, 1)
    load = burst(10.0, 6)
    notices = run_segmenter(stragglers + load, CFG)
    assert [e.kept for e in ends(notices)] == [False, False, True]
    assert [s.events for s in segment_batch(stragglers + load, CFG)] == [tuple(load)]


def test_tick_closes_on_silence_and_the_next_packet_starts_fresh() -> None:
    seg = Segmenter(CFG)
    for e in burst(0.0, 4):
        seg.feed(e)
    assert seg.tick(0.3 + 0.99) == []  # before the deadline: nothing
    closed = seg.tick(0.3 + 1.0)
    assert len(closed) == 1 and isinstance(closed[0], SegmentEnd)
    assert closed[0].segment.end_reason == END_GAP and closed[0].kept
    assert seg.state is State.IDLE
    started = seg.feed(PacketEvent(9.0, OUT, 50))
    assert started == [SegmentStart(1, 9.0)]


def test_tick_closes_at_max_duration() -> None:
    cfg = CFG.model_copy(update={"max_packets": 1000})
    seg = Segmenter(cfg)
    for e in burst(0.0, 40):  # 0.0 .. 3.9
        seg.feed(e)
    seg.feed(PacketEvent(4.5, IN, 10))
    out = seg.tick(5.0)
    assert out and out[0].segment.end_reason == END_MAX_DURATION
    assert seg.state is State.WAIT_GAP
    assert seg.feed(PacketEvent(5.2, IN, 10)) == []  # still inside the gap wait
    assert seg.ignored == 1


def test_times_going_backwards_are_clamped() -> None:
    seg = Segmenter(CFG)
    seg.feed(PacketEvent(1.0, IN, 10))
    seg.feed(PacketEvent(0.999, IN, 11))
    out = seg.finish()
    assert [e.t for e in out[0].segment.events] == [1.0, 1.0]
    assert seg.clamped == 1


def test_end_t_turns_the_final_segment_into_a_gap_close() -> None:
    events = burst(0.0, 5)
    assert segment_batch(events, CFG)[0].end_reason == END_EOF
    assert segment_batch(events, CFG, end_t=100.0)[0].end_reason == END_GAP


def test_deterministic() -> None:
    events = burst(0.0, 30, step=0.3) + burst(20.0, 12)
    assert run_segmenter(events, CFG) == run_segmenter(events, CFG)


def test_version_tag_tracks_parameters() -> None:
    v = segmenter_version(CFG)
    assert v.startswith("1-") and len(v) == 2 + 8
    assert segmenter_version(CFG.model_copy()) == v
    for field, value in [("idle_gap_s", 1.5), ("max_trace_s", 6.0), ("min_packets", 4)]:
        assert segmenter_version(CFG.model_copy(update={field: value})) != v


def test_config_rejects_min_above_max() -> None:
    with pytest.raises(ValueError):
        SegmenterConfig(idle_gap_s=1, max_trace_s=5, max_packets=3, min_packets=4)


# --- batch == stream -------------------------------------------------------------------------

# Gaps cluster around the interesting boundaries: tiny, just below/at/above idle_gap, and long.
GAPS = st.one_of(
    st.floats(0.0, 0.3),
    st.sampled_from([0.0, 0.999, 1.0, 1.001, 4.0, 5.0, 7.5]),
    st.floats(0.0, 3.0),
)
EVENTS = st.lists(
    st.tuples(GAPS, st.sampled_from([OUT, IN]), st.integers(1, 1448)), min_size=0, max_size=60
)
TICK_FRACTIONS = st.lists(st.sampled_from([0.0, 0.25, 0.5, 0.999, 1.0]), max_size=3)
CONFIGS = st.builds(
    SegmenterConfig,
    idle_gap_s=st.sampled_from([0.5, 1.0, 2.0]),
    max_trace_s=st.sampled_from([3.0, 5.0, 10.0]),
    max_packets=st.integers(1, 12),
    min_packets=st.just(1),
).map(lambda c: c.model_copy(update={"min_packets": min(3, c.max_packets)}))


def build(raw: list[tuple[float, int, int]]) -> list[PacketEvent]:
    times = list(itertools.accumulate(g for g, _, _ in raw))
    return [PacketEvent(t, d, n) for t, (_, d, n) in zip(times, raw, strict=True)]


@settings(max_examples=400, deadline=None)
@given(raw=EVENTS, cfg=CONFIGS, data=st.data())
def test_stream_with_ticks_equals_batch(raw, cfg: SegmenterConfig, data) -> None:
    events = build(raw)
    end_t = (events[-1].t if events else 0.0) + data.draw(st.sampled_from([0.0, 0.5, 100.0]))

    live = Segmenter(cfg)
    streamed = []
    prev_t = events[0].t if events else 0.0
    for e in events:
        # Ticks anywhere in (prev packet, this packet], including both deadlines exactly.
        span = e.t - prev_t
        ticks = [prev_t + f * span for f in data.draw(TICK_FRACTIONS)]
        ticks += [prev_t + cfg.idle_gap_s] if prev_t + cfg.idle_gap_s <= e.t else []
        if live.current_start_t is not None and live.current_start_t + cfg.max_trace_s <= e.t:
            ticks.append(live.current_start_t + cfg.max_trace_s)
        for now in sorted(ticks):
            streamed += live.tick(now)
        streamed += live.feed(e)
        prev_t = e.t
    streamed += live.tick(end_t)
    streamed += live.finish()

    assert streamed == run_segmenter(events, cfg, end_t)
    assert [n.segment for n in streamed if isinstance(n, SegmentEnd) and n.kept] == segment_batch(
        events, cfg, end_t
    )
    # Every packet is in exactly one closed segment, or was ignored after a cap hit.
    closed = sum(n.segment.n_packets for n in streamed if isinstance(n, SegmentEnd))
    assert closed + live.ignored == len(events)
