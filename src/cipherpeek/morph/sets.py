"""Anonymity sets (task 8.3, ADR-007 point 4): the monitored sites split into equal sets of K.

The cost of a candidate set S is the expected padding of its template: the per-slot `quantile` of
the demand of every trace of S (one template, P = 1), in cells, against each member's median real
bytes, summed over the members as relative padding. `best_partition` searches every partition of
the sites into equal sets of K exhaustively (12 sites: at most 15 400 partitions) and returns the
one with the lowest mean relative padding over sites. Ties go to the partition found first in a
fixed (sorted) order, so the result is deterministic.
"""

import itertools
from collections.abc import Callable, Iterator, Sequence

import numpy as np

from cipherpeek.morph.bursts import pad_to

SetCost = Callable[[tuple[str, ...]], float]


def quantile_plan(demands: Sequence[np.ndarray], q: float) -> np.ndarray:
    """Per-slot `q` quantile (method "higher": an actual member value) of (2, n) demand arrays of
    any lengths, as int64 (2, max n). Trailing slots that are zero in both rows are dropped."""
    n = max(a.shape[1] for a in demands)
    stack = np.stack([pad_to(a, n) for a in demands])
    plan = np.quantile(stack, q, axis=0, method="higher").astype(np.int64)
    busy = np.flatnonzero(plan.any(axis=0))
    return plan[:, : int(busy[-1]) + 1] if len(busy) else plan[:, :0]


def relative_padding_cost(
    demands_by_site: dict[str, list[np.ndarray]],
    real_bytes_by_site: dict[str, list[int]],
    q: float,
    cell: int,
) -> SetCost:
    """The cost of a set: sum over its members of (template bytes − median real bytes) / median."""
    median = {s: float(np.median(v)) for s, v in real_bytes_by_site.items()}

    def cost(members: tuple[str, ...]) -> float:
        plan = quantile_plan([a for s in members for a in demands_by_site[s]], q)
        cells = int(plan.sum())
        return sum((cells * cell - median[s]) / median[s] for s in members)

    return cost


def partitions(items: Sequence[str], k: int) -> Iterator[list[tuple[str, ...]]]:
    """Every partition of `items` into sets of size `k`, each set in input order."""
    if not items:
        yield []
        return
    first, rest = items[0], items[1:]
    for comb in itertools.combinations(rest, k - 1):
        chosen = (first, *comb)
        remaining = [x for x in rest if x not in comb]
        for p in partitions(remaining, k):
            yield [chosen, *p]


def best_partition(
    sites: Sequence[str], k: int, cost: SetCost
) -> tuple[list[tuple[str, ...]], float]:
    """The partition with the lowest mean cost per site, and that mean."""
    sites = sorted(sites)
    if k < 1 or len(sites) % k:
        raise ValueError(f"K={k} does not divide {len(sites)} sites")
    cache: dict[tuple[str, ...], float] = {}

    def c(s: tuple[str, ...]) -> float:
        if s not in cache:
            cache[s] = cost(s)
        return cache[s]

    best, best_cost = None, float("inf")
    for p in partitions(sites, k):
        total = sum(c(s) for s in p)
        if total < best_cost:
            best, best_cost = p, total
    assert best is not None
    return best, best_cost / len(sites)


def partition_cost(partition: Sequence[Sequence[str]], cost: SetCost) -> float:
    """Mean cost per site of a given partition (e.g. the `group_hint` grouping)."""
    n = sum(len(s) for s in partition)
    return sum(cost(tuple(sorted(s))) for s in partition) / n
