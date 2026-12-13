"""Cross-validation splits by collection round (task 4.4, EXPERIMENTS §2, ADR-009, rule 4).

* `loro_folds`: leave-one-round-out. One fold per round: test on that round, train on the others.
* `open_world_folds`: the site-disjoint open-world split (EXPERIMENTS §2.3). Unmonitored sites are
  partitioned into as many disjoint groups as there are rounds (`unmonitored_groups`), and round i
  is paired with group i (both in sorted order). Fold i tests on the monitored traces of round i
  plus every trace of the unmonitored sites in group i, and trains on everything else that is
  neither in round i nor in group i. No unmonitored test site is ever seen in training, and no
  training trace comes from the test round.

Both take an optional `subset` of row indices, which is how inner folds (hyperparameter search,
threshold choice) are built from an outer fold's training rows only. Every fold is checked on
construction (`FoldError`): disjoint train/test, no test round in training, every class present
in train and test, and for open world no unmonitored site on both sides.
"""

from dataclasses import dataclass

import numpy as np


class FoldError(AssertionError):
    pass


@dataclass(frozen=True)
class Fold:
    name: str  # the test round (open world: "<round>+g<group>")
    train: np.ndarray  # row indices
    test: np.ndarray


def _subset(n: int, subset: np.ndarray | None) -> np.ndarray:
    return np.arange(n) if subset is None else np.asarray(subset, dtype=np.intp)


def _check_classes(fold: Fold, labels: np.ndarray, classes: set[str]) -> None:
    for side in ("train", "test"):
        have = set(labels[getattr(fold, side)])
        if have != classes:
            raise FoldError(f"fold {fold.name}: {side} lacks classes {sorted(classes - have)}")


def loro_folds(
    rounds: np.ndarray, labels: np.ndarray, subset: np.ndarray | None = None
) -> list[Fold]:
    """Leave-one-round-out over the rows in `subset` (default: all rows)."""
    rows = _subset(len(rounds), subset)
    rs = rounds[rows]
    uniq = sorted(set(rs))
    if len(uniq) < 2:
        raise FoldError(f"LORO needs at least 2 rounds, got {uniq}")
    classes = set(labels[rows])
    folds = []
    for r in uniq:
        fold = Fold(name=str(r), train=rows[rs != r], test=rows[rs == r])
        if set(rounds[fold.train]) & set(rounds[fold.test]):
            raise FoldError(f"fold {fold.name}: a round is on both sides")
        _check_classes(fold, labels, classes)
        folds.append(fold)
    return folds


def unmonitored_groups(
    site_ids: list[str] | np.ndarray, n_groups: int, seed: int
) -> dict[str, int]:
    """Seeded partition of the unmonitored sites into `n_groups` disjoint groups (sizes differ
    by at most one). Groups are numbered 0..n_groups-1."""
    sites = sorted(set(site_ids))
    if len(sites) < n_groups:
        raise FoldError(f"{len(sites)} unmonitored sites can't form {n_groups} groups")
    order = np.random.default_rng(seed).permutation(len(sites))
    return {sites[j]: pos % n_groups for pos, j in enumerate(order)}


def open_world_folds(
    rounds: np.ndarray,
    kinds: np.ndarray,
    site_ids: np.ndarray,
    labels: np.ndarray,
    groups: dict[str, int],
    subset: np.ndarray | None = None,
) -> list[Fold]:
    """Site-disjoint open-world folds over the rows in `subset` (default: all rows)."""
    rows = _subset(len(rounds), subset)
    mon = kinds[rows] == "monitored"
    unmon_rows = rows[~mon]
    if not len(unmon_rows):
        raise FoldError("open world needs unmonitored traces")
    row_group = np.full(len(rounds), -1)
    row_group[unmon_rows] = [groups[s] for s in site_ids[unmon_rows]]
    round_list = sorted(set(rounds[rows]))
    group_list = sorted(set(row_group[unmon_rows]))
    if len(round_list) != len(group_list) or len(round_list) < 2:
        raise FoldError(
            f"open world pairs rounds with groups: {len(round_list)} rounds, "
            f"{len(group_list)} unmonitored groups"
        )
    classes = set(labels[rows])
    folds = []
    for r, g in zip(round_list, group_list, strict=True):
        in_round = rounds[rows] == r
        in_group = row_group[rows] == g
        test = rows[(mon & in_round) | in_group]
        train = rows[~in_round & ~in_group]
        fold = Fold(name=f"{r}+g{g}", train=train, test=test)
        if set(rounds[train]) & {r}:
            raise FoldError(f"fold {fold.name}: the test round is in training")
        test_unmon = set(site_ids[test][kinds[test] != "monitored"])
        train_unmon = set(site_ids[train][kinds[train] != "monitored"])
        if test_unmon & train_unmon:
            raise FoldError(f"fold {fold.name}: unmonitored sites on both sides")
        if set(train) & set(test):
            raise FoldError(f"fold {fold.name}: a row is on both sides")
        _check_classes(fold, labels, classes)
        folds.append(fold)
    return folds
