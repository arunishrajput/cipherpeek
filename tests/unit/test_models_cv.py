"""CV splits (task 4.4): no round leakage, every fold has every site, the open-world split is
site-disjoint, and inner folds never touch the outer test fold. Synthetic metadata only."""

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from cipherpeek.models import cv
from cipherpeek.models.dataset import UNMONITORED


def meta(
    n_mon: int = 12, n_unmon: int = 20, rounds: int = 5, visits: int = 6, uvisits: int = 2
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    r, k, s = [], [], []
    for i in range(1, rounds + 1):
        for m in range(n_mon):
            for _ in range(visits):
                r.append(f"r{i:02d}"), k.append("monitored"), s.append(f"m{m:02d}")
        for u in range(n_unmon):
            for _ in range(uvisits):
                r.append(f"r{i:02d}"), k.append("unmonitored"), s.append(f"u{u:02d}")
    rounds_, kinds, sites = np.array(r), np.array(k), np.array(s)
    labels = np.where(kinds == "monitored", sites, UNMONITORED)
    return rounds_, kinds, sites, labels


def test_loro_holds_out_whole_rounds_and_covers_every_row_once() -> None:
    rounds, kinds, sites, _ = meta(n_unmon=0)
    folds = cv.loro_folds(rounds, sites)
    assert [f.name for f in folds] == ["r01", "r02", "r03", "r04", "r05"]
    tested = np.concatenate([f.test for f in folds])
    assert sorted(tested) == list(range(len(rounds)))  # every row tested exactly once
    for f in folds:
        assert set(rounds[f.test]) == {f.name}
        assert f.name not in set(rounds[f.train])
        assert set(sites[f.test]) == set(sites) == set(sites[f.train])
        assert len(f.train) + len(f.test) == len(rounds)


def test_inner_loro_stays_inside_the_outer_training_rows() -> None:
    rounds, _, sites, _ = meta(n_unmon=0)
    outer = cv.loro_folds(rounds, sites)[2]
    inner = cv.loro_folds(rounds, sites, subset=outer.train)
    assert len(inner) == 4 and outer.name not in {f.name for f in inner}
    for f in inner:
        assert set(f.train) | set(f.test) == set(outer.train)
        assert not set(f.test) & set(outer.test) and not set(f.train) & set(outer.test)


def test_loro_refuses_a_round_missing_a_site() -> None:
    rounds, _, sites, _ = meta(n_unmon=0)
    keep = ~((rounds == "r03") & (sites == "m05"))
    with pytest.raises(cv.FoldError, match="lacks classes"):
        cv.loro_folds(rounds[keep], sites[keep])
    with pytest.raises(cv.FoldError, match="at least 2 rounds"):
        cv.loro_folds(rounds[rounds == "r01"], sites[rounds == "r01"])


def test_unmonitored_groups_partition_the_sites() -> None:
    sites = [f"u{u:02d}" for u in range(20)]
    g = cv.unmonitored_groups(sites, 5, seed=0)
    assert set(g) == set(sites)
    assert sorted(np.bincount(list(g.values()))) == [4, 4, 4, 4, 4]
    assert g == cv.unmonitored_groups(list(reversed(sites)), 5, seed=0)  # order-independent
    assert g != cv.unmonitored_groups(sites, 5, seed=1)
    with pytest.raises(cv.FoldError):
        cv.unmonitored_groups(sites[:3], 5, seed=0)


def check_open_world(folds: list[cv.Fold], rounds, kinds, sites) -> None:  # noqa: ANN001
    for f in folds:
        test_round = f.name.split("+")[0]
        mon_test = f.test[kinds[f.test] == "monitored"]
        assert set(rounds[mon_test]) == {test_round}
        assert test_round not in set(rounds[f.train])
        tu = set(sites[f.test][kinds[f.test] == "unmonitored"])
        assert tu and not tu & set(sites[f.train][kinds[f.train] == "unmonitored"])
        assert not set(f.train) & set(f.test)


def test_open_world_split_is_site_disjoint_and_round_disjoint() -> None:
    rounds, kinds, sites, labels = meta()
    groups = cv.unmonitored_groups(sites[kinds == "unmonitored"], 5, seed=0)
    folds = cv.open_world_folds(rounds, kinds, sites, labels, groups)
    assert len(folds) == 5
    check_open_world(folds, rounds, kinds, sites)
    tested = np.concatenate([f.test for f in folds])
    assert sorted(tested) == list(range(len(rounds)))  # every trace is tested exactly once
    f = folds[0]
    assert (kinds[f.test] == "monitored").sum() == 12 * 6  # one round of the monitored sites
    assert (kinds[f.test] == "unmonitored").sum() == 4 * 5 * 2  # one group, all its traces
    assert len(set(sites[f.train][kinds[f.train] == "unmonitored"])) == 16


def test_inner_open_world_folds_never_see_the_outer_test_fold() -> None:
    rounds, kinds, sites, labels = meta()
    groups = cv.unmonitored_groups(sites[kinds == "unmonitored"], 5, seed=0)
    for outer in cv.open_world_folds(rounds, kinds, sites, labels, groups):
        inner = cv.open_world_folds(rounds, kinds, sites, labels, groups, subset=outer.train)
        assert len(inner) == 4
        check_open_world(inner, rounds, kinds, sites)
        for f in inner:
            assert set(f.train) | set(f.test) <= set(outer.train)
            assert not (set(f.train) | set(f.test)) & set(outer.test)


@settings(max_examples=40, deadline=None)
@given(
    n_rounds=st.integers(2, 6),
    n_mon=st.integers(2, 6),
    extra_unmon=st.integers(0, 6),
    seed=st.integers(0, 10_000),
)
def test_open_world_invariants_hold_for_any_shape(
    n_rounds: int, n_mon: int, extra_unmon: int, seed: int
) -> None:
    rounds, kinds, sites, labels = meta(
        n_mon=n_mon, n_unmon=n_rounds + extra_unmon, rounds=n_rounds, visits=2, uvisits=1
    )
    groups = cv.unmonitored_groups(sites[kinds == "unmonitored"], n_rounds, seed=seed)
    folds = cv.open_world_folds(rounds, kinds, sites, labels, groups)
    check_open_world(folds, rounds, kinds, sites)
    assert sorted(np.concatenate([f.test for f in folds])) == list(range(len(rounds)))
    for f in cv.loro_folds(rounds[kinds == "monitored"], sites[kinds == "monitored"]):
        assert not set(rounds[kinds == "monitored"][f.train]) & {f.name}


def test_open_world_refuses_mismatched_rounds_and_groups() -> None:
    rounds, kinds, sites, labels = meta()
    groups = cv.unmonitored_groups(sites[kinds == "unmonitored"], 4, seed=0)
    with pytest.raises(cv.FoldError, match="pairs rounds with groups"):
        cv.open_world_folds(rounds, kinds, sites, labels, groups)
    mon = kinds == "monitored"
    with pytest.raises(cv.FoldError, match="needs unmonitored"):
        cv.open_world_folds(rounds[mon], kinds[mon], sites[mon], labels[mon], groups)
