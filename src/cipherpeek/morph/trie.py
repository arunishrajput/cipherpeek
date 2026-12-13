"""Radix trie over normalized direction prefixes (task 8.5, ADR-007 point 7).

Keys are tuples of prefix symbols (`bursts.prefix_symbols`); each inserted key carries a value (a
template id). The trie is path-compressed: an edge holds a run of symbols, and a node exists only
where keys branch or end. Every node keeps the value counts of all keys in its subtree, its
*support*.

- `lookup(key, min_support)` walks the key as far as it matches and returns the deepest position
  whose support is at least `min_support` (a key that diverges inside an edge matches that edge's
  common part, whose keys are the child's). The root always answers, so a lookup never fails.
- `prune(min_support)` removes every subtree with less support, then re-compresses. Lookups after
  pruning give the same answer as lookups with that `min_support` before.
- `choose(counts, seed, nonce)` draws one value in proportion to its count with an RNG seeded by
  (seed, nonce): deterministic for a given session nonce, random across page loads.
"""

import hashlib
import random
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field

Key = tuple[int, ...]


@dataclass
class _Node:
    counts: Counter[str] = field(default_factory=Counter)
    edges: dict[int, tuple[Key, "_Node"]] = field(default_factory=dict)

    @property
    def support(self) -> int:
        return sum(self.counts.values())


@dataclass(frozen=True)
class Match:
    depth: int  # how many symbols of the key the answer matched
    counts: Counter[str]  # value counts of the training keys sharing that prefix

    @property
    def support(self) -> int:
        return sum(self.counts.values())


def _lcp(a: Sequence[int], b: Sequence[int]) -> int:
    n = 0
    for x, y in zip(a, b, strict=False):
        if x != y:
            break
        n += 1
    return n


class RadixTrie:
    def __init__(self) -> None:
        self._root = _Node()

    def __len__(self) -> int:
        return self._root.support

    def insert(self, key: Sequence[int], value: str) -> None:
        key = tuple(key)
        node = self._root
        node.counts[value] += 1
        i = 0
        while i < len(key):
            edge = node.edges.get(key[i])
            if edge is None:
                leaf = _Node(Counter({value: 1}))
                node.edges[key[i]] = (key[i:], leaf)
                return
            label, child = edge
            common = _lcp(label, key[i:])
            if common < len(label):  # split the edge at the divergence point
                mid = _Node(child.counts.copy(), {label[common]: (label[common:], child)})
                node.edges[key[i]] = (label[:common], mid)
                child = mid
            child.counts[value] += 1
            node = child
            i += common

    def lookup(self, key: Sequence[int], min_support: int = 1) -> Match:
        key = tuple(key)
        node, i = self._root, 0
        best = Match(0, self._root.counts.copy())
        while i < len(key):
            edge = node.edges.get(key[i])
            if edge is None:
                break
            label, child = edge
            common = _lcp(label, key[i:])
            if child.support < min_support:
                break
            best = Match(i + common, child.counts.copy())
            if common < len(label):
                break
            node, i = child, i + common
        return best

    def prune(self, min_support: int) -> int:
        """Drop subtrees with support < `min_support`; returns how many keys were cut off."""
        removed = self._prune(self._root, min_support)
        self._compress(self._root)
        return removed

    def _prune(self, node: _Node, min_support: int) -> int:
        removed = 0
        for sym in list(node.edges):
            _, child = node.edges[sym]
            if child.support < min_support:
                removed += child.support
                del node.edges[sym]
            else:
                removed += self._prune(child, min_support)
        return removed

    def _compress(self, node: _Node) -> None:
        for sym in list(node.edges):
            label, child = node.edges[sym]
            # A node with one child and no key ending at it is not a branch point: merge them.
            while len(child.edges) == 1:
                (sub_label, grandchild) = next(iter(child.edges.values()))
                if grandchild.support != child.support:
                    break
                label, child = label + sub_label, grandchild
            node.edges[sym] = (label, child)
            self._compress(child)

    def nodes(self) -> Iterator[tuple[Key, int]]:
        """Every node below the root as (full prefix, support), depth first (for tests/stats)."""

        def walk(node: _Node, prefix: Key) -> Iterator[tuple[Key, int]]:
            for label, child in node.edges.values():
                yield prefix + label, child.support
                yield from walk(child, prefix + label)

        yield from walk(self._root, ())


def choose(counts: Counter[str], seed: int, nonce: str) -> str:
    """One value drawn in proportion to its count, from an RNG seeded by (seed, nonce)."""
    if not counts:
        raise ValueError("nothing to choose from")
    digest = hashlib.sha256(f"{seed}:{nonce}".encode()).digest()
    rng = random.Random(int.from_bytes(digest[:8], "big"))
    values = sorted(counts)
    return rng.choices(values, weights=[counts[v] for v in values], k=1)[0]
