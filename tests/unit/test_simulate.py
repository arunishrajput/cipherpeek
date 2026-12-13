"""The offline simulator (task 8.7, EXPERIMENTS §4): hypothesis property tests that the defenses
only add. Real bytes per direction are preserved and in order, nothing is dropped, no real byte
waits longer than the delay budget (cells beyond the schedule are accounted as forced or tail),
and the output is deterministic given its seed / nonce."""

import numpy as np
from hypothesis import given, settings
from hypothesis import strategies as st
from morph_fakes import toy_recs, traces

from cipherpeek.common.schema import IN, OUT, TRACE_DTYPE
from cipherpeek.common.tracestore import validate_trace
from cipherpeek.eval.simulate import nonce_for, simulate_mode1, simulate_mode2
from cipherpeek.morph.build import build_book
from cipherpeek.morph.config import load_mode2_design, make_params
from cipherpeek.morph.engine import FORCED, SCHEDULED, TAIL, run_direction
from cipherpeek.tunnel.config import load_tunnel_config

DESIGN = load_mode2_design()
MODE1 = load_tunnel_config().shaping.mode1
CELL = 1448


@st.composite
def runs(draw: st.DrawFn):
    n = draw(st.integers(0, 50))
    t = sorted(draw(st.lists(st.floats(0, 3), min_size=n, max_size=n)))
    length = draw(st.lists(st.integers(1, 5000), min_size=n, max_size=n))
    plan = draw(st.lists(st.integers(0, 4), max_size=80))
    d = draw(st.integers(1, 8))
    tail = draw(st.integers(1, 5))
    quantum = draw(st.integers(1, 8))
    return (
        np.array(t),
        np.array(length, dtype=np.int64),
        np.array(plan, dtype=np.int64),
        d,
        tail,
        quantum,
    )


@settings(max_examples=150, deadline=None)
@given(runs())
def test_engine_only_adds(case) -> None:
    t, length, plan, d, tail, quantum = case
    slot = 0.05
    run = run_direction(t, length, plan, slot, d, CELL, tail, quantum)
    # nothing dropped, nothing invented: every real byte is carried exactly once
    assert int(run.carried.sum()) == int(length.sum())
    assert np.all((run.carried >= 0) & (run.carried <= CELL))
    # every event delivered, in order (FIFO), never before it arrived, within the budget
    if len(t):
        assert np.all(run.delivered_slot >= 0)
        assert np.all(np.diff(run.delivered_slot) >= 0)
        sent_at = run.delivered_slot * slot
        assert np.all(sent_at >= t - 1e-9)
        assert np.all(sent_at - t <= d * slot + 1e-9)
    # the schedule is followed exactly while it lasts; anything beyond it is forced or tail
    sched = run.kind == SCHEDULED
    per_slot = np.bincount(run.cell_slot[sched], minlength=len(plan))[: len(plan)]
    assert per_slot.tolist() == plan.tolist()
    assert set(run.kind.tolist()) <= {SCHEDULED, FORCED, TAIL}
    assert np.all(run.cell_slot[run.kind == TAIL] >= len(plan))
    # deterministic
    again = run_direction(t, length, plan, slot, d, CELL, tail, quantum)
    assert np.array_equal(again.carried, run.carried) and np.array_equal(again.kind, run.kind)


BOOK = build_book(  # every load routed by the prefix trie (the fallback)
    toy_recs(),
    [("big", "mid"), ("small", "tiny")],
    make_params(DESIGN, K=2, P=2, delay_ms=200, routing="trie"),
)
DEST_BOOK = build_book(
    toy_recs(),
    [("big", "mid"), ("small", "tiny")],
    make_params(DESIGN, K=2, P=2, delay_ms=200, routing="destination"),
)


@settings(max_examples=60, deadline=None)
@given(
    traces(max_n=80, span=6.0),
    st.text(min_size=1, max_size=8),
    st.sampled_from(["trie", "destination"]),
)
def test_mode2_preserves_real_bytes_within_budget(trace: np.ndarray, nonce: str, how: str) -> None:
    book = BOOK if how == "trie" else DEST_BOOK
    res = simulate_mode2(trace, book, nonce, true_set=0)
    validate_trace(res.trace)
    assert set(np.unique(res.trace["length"]).tolist()) == {CELL}  # only cells on the wire
    for run, direction in zip(res.runs, (OUT, IN), strict=True):
        real = int(trace["length"][trace["direction"] == direction].sum())
        assert int(run.carried.sum()) == real
        assert run.n_cells * CELL >= real  # add-only on the wire
        assert int(np.sum(res.trace["direction"] == direction)) == run.n_cells
    assert res.max_delay_s <= book.params.delay_ms / 1000 + 1e-9
    assert res.routed_set == book.template_set[res.template_id]
    again = simulate_mode2(trace, book, nonce, true_set=0)
    assert again.template_id == res.template_id
    assert np.array_equal(again.trace, res.trace)


def test_mode2_routing_follows_the_nonce_and_destination_the_true_set() -> None:
    trace = toy_recs(seed=1)[0].trace
    picks = {simulate_mode2(trace, BOOK, nonce_for(f"x{i}", 0)).template_id for i in range(40)}
    assert len(picks) > 1  # many-to-many: the same trace maps to several templates
    for i in range(20):
        res = simulate_mode2(trace, DEST_BOOK, nonce_for(f"x{i}", 0), true_set=1)
        assert res.routed_set == 1 and res.trie_depth == -1


@settings(max_examples=60, deadline=None)
@given(traces(max_n=80, span=6.0), st.integers(0, 2**16))
def test_mode1_pads_real_packets_and_only_adds(trace: np.ndarray, seed: int) -> None:
    res = simulate_mode1(trace, MODE1, np.random.default_rng(seed), busy_ms=1.0)
    validate_trace(res.trace)
    sizes = {b + 22 for b in MODE1.buckets}
    assert set(np.unique(res.trace["length"]).tolist()) <= sizes
    assert len(res.trace) == len(trace) + res.pad_packets["up"] + res.pad_packets["down"]
    for direction in (OUT, IN):
        real = trace["length"][trace["direction"] == direction]
        out = res.trace["length"][res.trace["direction"] == direction]
        assert out.sum() >= real.sum()
    again = simulate_mode1(trace, MODE1, np.random.default_rng(seed), busy_ms=1.0)
    assert np.array_equal(again.trace, res.trace)


def test_mode1_cover_only_while_active() -> None:
    # two real packets 3 s apart: PADs only within 0.5 s after each
    trace = np.array([(0.0, OUT, 100), (3.0, IN, 1448)], dtype=TRACE_DTYPE)
    res = simulate_mode1(trace, MODE1, np.random.default_rng(1), busy_ms=1.0)
    t = res.trace["t"]
    window = MODE1.active_window_ms / 1000
    assert np.all((t <= window) | ((t >= 3.0) & (t <= 3.0 + window)))
