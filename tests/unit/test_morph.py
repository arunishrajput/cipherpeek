"""Mode 2 design pieces (tasks 8.2–8.6, ADR-007): bursts and normalization, demand, the radix
trie (insert, longest-prefix lookup, pruning), the seeded draw, set partitions and books."""

from collections import Counter

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from morph_fakes import ev, toy_recs, traces

from cipherpeek.common.schema import IN, OUT
from cipherpeek.morph import bursts
from cipherpeek.morph.build import build_book, config_id, load_book, write_book
from cipherpeek.morph.config import load_mode2_design, make_params
from cipherpeek.morph.engine import FORCED, run_direction
from cipherpeek.morph.sets import best_partition, partition_cost, partitions, quantile_plan
from cipherpeek.morph.trie import RadixTrie, choose

DESIGN = load_mode2_design()


# --- bursts and normalization (8.2) -----------------------------------------------------------


def test_to_bursts_runs() -> None:
    b = bursts.to_bursts(ev([(0, OUT, 100), (0.1, OUT, 50), (0.2, IN, 1448), (0.3, OUT, 7)]))
    assert [(x.direction, x.packets, x.bytes) for x in b] == [
        (OUT, 2, 150),
        (IN, 1, 1448),
        (OUT, 1, 7),
    ]
    assert (b[0].t_start, b[0].t_end) == (0, 0.1)
    assert bursts.to_bursts(ev([])) == []


@given(traces())
def test_bursts_round_trip(trace: np.ndarray) -> None:
    b = bursts.to_bursts(trace)
    assert bursts.to_bursts(bursts.from_bursts(b)) == b
    assert sum(x.bytes for x in b) == int(trace["length"].sum())


def test_bucket_and_prefix_symbols() -> None:
    assert [bursts.bucket(n, 512, 4) for n in (1, 511, 512, 1023, 1024, 4096, 10**9)] == [
        0,
        0,
        1,
        1,
        2,
        4,
        4,
    ]
    trace = ev([(0, OUT, 300), (0.01, OUT, 300), (0.02, IN, 5000), (0.03, OUT, 10), (0.04, IN, 1)])
    # runs: up 600 B -> bucket 1, down 5000 B -> bucket 4 (clipped), up 10 B -> 0, down 1 B -> 0
    assert bursts.prefix_symbols(trace, 512, 4, 8) == (2, -5, 1, -1)
    assert bursts.prefix_symbols(trace, 512, 4, 2) == (2, -5)


def test_demand_serves_within_budget() -> None:
    b = np.array([0, 3000, 0, 0, 1448, 0], dtype=np.int64)
    dem = bursts.demand(b, 2, 1448)
    # window of the previous 2 slots, spread over 2 slots: ceil(W / (2 * 1448))
    assert dem.tolist() == [0, 0, 2, 2, 0, 1]
    with pytest.raises(ValueError):
        bursts.demand(b, 0, 1448)


@settings(max_examples=60, deadline=None)
@given(traces(), st.integers(1, 8))
def test_own_demand_never_forces(trace: np.ndarray, d: int) -> None:
    """A direction whose plan is its own demand never needs a forced cell (the budget holds)."""
    slot = 0.05
    dem = bursts.trace_demand(trace, slot, d, 1448)
    for row, direction in enumerate((OUT, IN)):
        m = trace["direction"] == direction
        run = run_direction(trace["t"][m], trace["length"][m], dem[row], slot, d, 1448, 1, 1)
        assert run.count(FORCED) == 0
        assert int(run.carried.sum()) == int(trace["length"][m].sum())


# --- radix trie (8.5) -------------------------------------------------------------------------


def test_trie_insert_and_longest_prefix() -> None:
    t = RadixTrie()
    for key, v in [((1, -2, 1), "a"), ((1, -2, 3), "b"), ((1, -2, 3), "b"), ((2,), "c")]:
        t.insert(key, v)
    assert len(t) == 4
    m = t.lookup((1, -2, 3, 9))
    assert (m.depth, m.counts) == (3, Counter({"b": 2}))
    m = t.lookup((1, -2))  # ends inside the shared part: the keys below it
    assert (m.depth, m.counts) == (2, Counter({"a": 1, "b": 2}))
    m = t.lookup((1, 5))  # diverges after one symbol
    assert (m.depth, m.counts) == (1, Counter({"a": 1, "b": 2}))
    m = t.lookup((7,))  # no match: the root answers
    assert (m.depth, m.support) == (0, 4)
    m = t.lookup((1, -2, 3), min_support=3)  # (1,-2,3) has support 2: stop one level up
    assert (m.depth, m.counts) == (2, Counter({"a": 1, "b": 2}))


def test_trie_is_path_compressed() -> None:
    t = RadixTrie()
    t.insert((1, 2, 3, 4), "a")
    t.insert((1, 2, 3, 4), "a")
    assert [p for p, _ in t.nodes()] == [(1, 2, 3, 4)]
    t.insert((1, 2, 9), "b")
    assert sorted(p for p, _ in t.nodes()) == [(1, 2), (1, 2, 3, 4), (1, 2, 9)]


keys = st.lists(st.integers(-4, 4).filter(lambda x: x != 0), max_size=6).map(tuple)


@settings(max_examples=80, deadline=None)
@given(
    st.lists(st.tuples(keys, st.sampled_from("abc")), min_size=1, max_size=40),
    keys,
    st.integers(1, 6),
)
def test_trie_prune_keeps_lookups(entries: list, query: tuple, m: int) -> None:
    t = RadixTrie()
    for k, v in entries:
        t.insert(k, v)
    before = t.lookup(query, min_support=m)
    t.prune(m)
    assert all(s >= m for _, s in t.nodes())
    assert t.lookup(query, min_support=m) == before
    assert t.lookup(query) == before  # after pruning, plain lookups stop at supported nodes


def test_choose_is_deterministic_and_proportional() -> None:
    counts = Counter({"x": 9, "y": 1})
    assert choose(counts, 0, "n1") == choose(counts, 0, "n1")
    picks = Counter(choose(counts, 0, f"n{i}") for i in range(2000))
    assert 0.85 < picks["x"] / 2000 < 0.95
    assert choose(Counter({"only": 1}), 5, "z") == "only"
    with pytest.raises(ValueError):
        choose(Counter(), 0, "n")


# --- regularized tail (8.6) -------------------------------------------------------------------


def test_tail_after_template_is_constant_rate_and_quantized() -> None:
    # 20 cells of data arrive in slot 0; the plan has 1 cell; d = 4 slots; tail 3 cells per slot.
    t = np.zeros(20)
    length = np.full(20, 1448)
    run = run_direction(t, length, np.array([0, 1]), 0.05, 4, 1448, 3, 4)
    assert int(run.carried.sum()) == 20 * 1448
    tail_cells = run.kind == 2
    assert np.bincount(run.cell_slot[tail_cells]).max() <= 3  # the constant tail rate
    assert np.sum(run.cell_slot >= 2) % 4 == 0  # the tail phase is padded to the quantum
    assert int(np.max(run.delivered_slot)) <= 4  # within the budget: forced cells at slot 4
    assert run.count(FORCED) == 10


# --- sets (8.3) -------------------------------------------------------------------------------


def test_partitions_enumerates_equal_sets() -> None:
    p = list(partitions(list("abcdef"), 2))
    assert len(p) == 15 and len({tuple(x) for x in p}) == 15
    assert len(list(partitions(list("abcdef"), 3))) == 10
    assert all(sorted(sum(x, ())) == list("abcdef") for x in p)


def test_best_partition_minimises_cost() -> None:
    size = {"a": 1, "b": 1.1, "c": 5, "d": 5.2, "e": 20, "f": 21}

    def cost(s: tuple[str, ...]) -> float:
        top = max(size[x] for x in s)
        return sum((top - size[x]) / size[x] for x in s)

    part, mean = best_partition(list(size), 2, cost)
    assert part == [("a", "b"), ("c", "d"), ("e", "f")]
    assert mean == pytest.approx(partition_cost(part, cost))
    with pytest.raises(ValueError):
        best_partition(list(size), 4, cost)


def test_quantile_plan_is_a_member_value_per_slot() -> None:
    a = np.array([[1, 2, 0], [0, 4, 0]])
    b = np.array([[3, 0], [1, 1]])
    plan = quantile_plan([a, b], 1.0)
    assert plan.tolist() == [[3, 2], [1, 4]]  # trailing all-zero slot dropped
    assert quantile_plan([a, b], 0.5).tolist() == [[3, 2], [1, 4]]  # "higher" of two = the max
    assert quantile_plan([a, b], 0.0).tolist() == [[1, 0], [0, 1]]


# --- books (8.4) ------------------------------------------------------------------------------


def test_build_book_templates_and_trie(tmp_path) -> None:
    params = make_params(DESIGN, K=2, P=2, delay_ms=200)
    recs = toy_recs()
    book = build_book(recs, [("big", "mid"), ("small", "tiny")], params)
    assert sorted(book.templates) == ["s0p0", "s0p1", "s1p0", "s1p1"]
    assert book.template_set == {"s0p0": 0, "s0p1": 0, "s1p0": 1, "s1p1": 1}
    assert book.global_plan.shape == (2, params.k_decide)
    assert len(book.keys) == len(recs) and len(book.trie) == len(recs)
    # every template is shared by both sites of its set (many-to-many)
    per = {t: s["n_traces"] for t, s in book.stats["templates"].items()}
    assert sum(per.values()) == len(recs)
    # trie routing: the global schedule, then the template from the decision slot on;
    # destination routing: the template from slot 0
    plan = book.plan("s0p0", 1, routed_by_trie=True)
    assert plan[: params.k_decide].tolist() == book.global_plan[1].tolist()
    assert plan[params.k_decide :].tolist() == book.templates["s0p0"][1, params.k_decide :].tolist()
    assert book.plan("s0p0", 1, routed_by_trie=False).tolist() == book.templates["s0p0"][1].tolist()
    # deterministic: same inputs, same book
    again = build_book(recs, [("big", "mid"), ("small", "tiny")], params)
    assert {t: a.tolist() for t, a in again.templates.items()} == {
        t: a.tolist() for t, a in book.templates.items()
    }
    path = write_book(book, tmp_path, {"toy": True}, "hash0")
    assert path.name == f"templates_{config_id(params, 'hash0')}.json"
    loaded = load_book(path)
    assert {t: a.tolist() for t, a in loaded.templates.items()} == {
        t: a.tolist() for t, a in book.templates.items()
    }
    assert loaded.trie.lookup((1,)) == book.trie.lookup((1,))
    assert "tiny" not in path.read_text()  # books carry set indices, never site names


def test_config_id_changes_with_params_and_data() -> None:
    a = make_params(DESIGN, K=2, P=1, delay_ms=100)
    b = make_params(DESIGN, K=2, P=1, delay_ms=150)
    assert config_id(a, "h") != config_id(b, "h") != config_id(b, "h2")
    with pytest.raises(ValueError):
        make_params(DESIGN, K=2, P=1, delay_ms=70)  # not a multiple of the slot
