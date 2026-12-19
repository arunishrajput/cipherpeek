"""Slot planning and resume (DATASET.md §4)."""

from collections import Counter

from collector_fakes import record
from hypothesis import given
from hypothesis import strategies as st

from cipherpeek.collector.config import Site
from cipherpeek.collector.plan import (
    SlotState,
    pending,
    plan,
    plan_round,
    round_id,
    round_number,
    slot_states,
)


def sites(n_mon: int = 3, n_unmon: int = 2) -> list[Site]:
    def s(i: str, kind: str) -> Site:
        return Site(id=i, url=f"https://{i}.org/", kind=kind, group_hint="g", notes="")

    return [s(f"m{i}", "monitored") for i in range(n_mon)] + [
        s(f"u{i}", "unmonitored") for i in range(n_unmon)
    ]


def test_round_ids() -> None:
    assert round_id(1) == "r01" and round_id(12) == "r12"
    assert round_number("r05") == 5


def test_every_site_in_every_round_with_the_right_counts() -> None:
    slots = plan(sites(), [1, 2, 3], visits=6, unmonitored_visits=2, seed=7)
    assert len(slots) == 3 * (3 * 6 + 2 * 2)
    for r in ("r01", "r02", "r03"):
        per_site = Counter(x.site_id for x in slots if x.round_id == r)
        assert per_site == {"m0": 6, "m1": 6, "m2": 6, "u0": 2, "u1": 2}
    assert len({x.key for x in slots}) == len(slots)  # keys are unique


def test_plan_is_deterministic_and_shuffled_per_round() -> None:
    a = plan_round(sites(), 1, 6, 2, seed=7)
    assert a == plan_round(list(reversed(sites())), 1, 6, 2, seed=7)  # YAML order is irrelevant
    b = plan_round(sites(), 2, 6, 2, seed=7)
    assert [x.site_id for x in a] != [x.site_id for x in b]  # rounds get different orders
    assert [x.site_id for x in a] != [x.site_id for x in plan_round(sites(), 1, 6, 2, seed=8)]


def test_resume_skips_ok_slots_and_counts_attempts() -> None:
    slots = plan(sites(), [1], 2, 1, seed=1)
    first, second, third = slots[0], slots[1], slots[2]
    recs = [
        record(first, attempt=1, status="quarantined"),
        record(first, attempt=2, status="ok"),
        record(second, attempt=1, status="quarantined"),
        record(second, attempt=2, status="quarantined"),
        record(second, attempt=3, status="quarantined"),
        record(third, attempt=1, status="ok", env="office"),  # other env: doesn't count
    ]
    states = slot_states(recs, "home-wifi", "m0")
    assert states[first.key] == SlotState(ok=True, attempts=2)
    assert states[second.key] == SlotState(ok=False, attempts=3)
    todo = pending(slots, states, max_attempts=3)
    assert first not in todo and second not in todo and third in todo
    assert len(todo) == len(slots) - 2
    assert second in pending(slots, states, max_attempts=None)  # --retry-exhausted
    assert [x for x in slots if x in todo] == todo  # plan order is kept


@given(st.integers(1, 5), st.integers(0, 4), st.integers(0, 3), st.integers(0, 2**31))
def test_plan_counts_property(n_rounds: int, visits: int, unmon: int, seed: int) -> None:
    ss = sites(2, 2)
    slots = plan(ss, range(1, n_rounds + 1), visits, unmon, seed)
    assert len(slots) == n_rounds * (2 * visits + 2 * unmon)
    assert len({x.key for x in slots}) == len(slots)
