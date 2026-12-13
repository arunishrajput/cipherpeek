"""Template books and anonymity sets from our own m0 traces (tasks 8.3–8.5, ADR-007).

A **book** is everything one Mode 2 configuration needs at both tunnel ends:
- the global schedule (cells per slot per direction) before the trie's decision time (used only
  for loads the trie routes: destinations not in the book);
- the templates: per set s and pool index p, id `s<s>p<p>`, the per-slot quantile of the demand
  of the traces dealt to (s, p). Each member site's traces are dealt at random (seeded) into the P
  subsets, so every template is shared by the K sites of its set (many-to-many);
- the radix trie: every training trace's client-view prefix key → its template id, pruned (the
  router for destinations not in the book; `routing: trie` routes every load with it).

Books carry set *indices* only, never site names; `sets_K<k>.json` maps indices to sites. Building
needs labels (which site a trace is), so this module is operator-side; the observer path never
imports it.
"""

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from cipherpeek.common import index
from cipherpeek.common.provenance import git_sha, utc_now, write_json
from cipherpeek.common.schema import IN, OUT, TRACE_DTYPE
from cipherpeek.common.tracestore import read_trace
from cipherpeek.models.dataset import Selector, select_records
from cipherpeek.morph.bursts import pad_to, prefix_symbols, trace_demand
from cipherpeek.morph.config import Mode2Params
from cipherpeek.morph.engine import run_direction
from cipherpeek.morph.sets import quantile_plan
from cipherpeek.morph.trie import RadixTrie, choose

MODE2_ALGO = 1  # bump on any change to how books are built or used (it is part of the config id)
DIRS = (OUT, IN)  # row 0 = up, row 1 = down


@dataclass(frozen=True)
class TraceRec:
    """One labelled m0 trace in memory (operator-side)."""

    site: str
    round_id: str
    trace_id: str
    trace: np.ndarray


def load_traces(data: Path, selector: Selector) -> tuple[list[TraceRec], str]:
    """The OK traces of a selection and its data hash."""
    recs = select_records(data, selector)
    out = [
        TraceRec(r.site_id, r.round_id, r.trace_id, read_trace(index.trace_file(data, r)))
        for r in recs
    ]
    return out, index.data_hash(data, recs)


def _split(trace: np.ndarray, direction: int) -> tuple[np.ndarray, np.ndarray]:
    m = trace["direction"] == direction
    return trace["t"][m], trace["length"][m].astype(np.int64)


def client_view(trace: np.ndarray, global_down: np.ndarray, params: Mode2Params) -> np.ndarray:
    """What the client knows at the decision time: its own real up events before `decide_ms`, and
    the real down bytes the exit delivered in the global schedule's cells before then."""
    decide_s = params.decide_ms / 1000
    up_t, up_len = _split(trace, OUT)
    dn_t, dn_len = _split(trace, IN)
    keep = dn_t < decide_s  # cells before the decision only depend on these (the engine is causal)
    run = run_direction(
        dn_t[keep],
        dn_len[keep],
        global_down,
        params.slot_s,
        params.d,
        params.cell_wire,
        params.tail_per_slot(1),
        params.tail.quantum,
    )
    cells = (run.carried > 0) & (run.cell_slot < params.k_decide)
    up = up_t < decide_s
    ev = np.zeros(int(up.sum()) + int(cells.sum()), dtype=TRACE_DTYPE)
    n_up = int(up.sum())
    ev["t"][:n_up], ev["direction"][:n_up], ev["length"][:n_up] = up_t[up], OUT, up_len[up]
    ev["t"][n_up:] = run.cell_slot[cells] * params.slot_s
    ev["direction"][n_up:] = IN
    ev["length"][n_up:] = run.carried[cells]
    return ev[np.argsort(ev["t"], kind="stable")]


def prefix_key(trace: np.ndarray, global_down: np.ndarray, params: Mode2Params) -> tuple[int, ...]:
    pp = params.prefix
    return prefix_symbols(
        client_view(trace, global_down, params), pp.base_bytes, pp.max_bucket, pp.symbols
    )


def _site_seed(seed: int, set_index: int, site: str) -> int:
    h = hashlib.sha256(f"{seed}:{set_index}:{site}".encode()).digest()
    return int.from_bytes(h[:8], "big")


def config_id(params: Mode2Params, data_hash: str) -> str:
    """First 8 hex of sha256 of {algo, params, data_hash}: a book is a deterministic function of
    these, so the id names the book (and, in P9, the mode tag m2-<id>)."""
    doc = {"algo": MODE2_ALGO, "params": params.model_dump(mode="json"), "data_hash": data_hash}
    canon = json.dumps(doc, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode()).hexdigest()[:8]


@dataclass
class Book:
    params: Mode2Params
    global_plan: np.ndarray  # (2, k_decide) cells per slot
    templates: dict[str, np.ndarray]  # template id -> (2, L) cells per slot from the load's start
    template_set: dict[str, int]
    keys: list[tuple[tuple[int, ...], str]]  # (prefix key, template id) of every training trace
    stats: dict[str, Any] = field(default_factory=dict)
    trie: RadixTrie = field(init=False)

    def __post_init__(self) -> None:
        self.trie = RadixTrie()
        for key, tid in self.keys:
            self.trie.insert(key, tid)
        self.trie.prune(self.params.prefix.min_support)

    def plan(self, template_id: str, row: int, routed_by_trie: bool) -> np.ndarray:
        """Cells per slot for direction row 0 (up) / 1 (down). A load routed by its destination
        follows the template from slot 0; one routed by the trie follows the global schedule
        until the decision slot, then the template."""
        if not routed_by_trie:
            return self.templates[template_id][row]
        kd = self.params.k_decide
        return np.concatenate([self.global_plan[row], self.templates[template_id][row, kd:]])

    def route(self, key: tuple[int, ...], nonce: str) -> tuple[str, int]:
        """Template id drawn from the trie's deepest supported match, and the match depth."""
        m = self.trie.lookup(key, self.params.prefix.min_support)
        return choose(m.counts, self.params.seed, nonce), m.depth

    def pick_in_set(self, set_index: int, nonce: str) -> str:
        """Destination routing: a template of the destination's set, uniformly (many-to-many)."""
        ids = Counter({t: 1 for t, s in self.template_set.items() if s == set_index})
        return choose(ids, self.params.seed, nonce)


def _dominated(dem: np.ndarray, plan: np.ndarray) -> bool:
    n = max(dem.shape[1], plan.shape[1])
    return bool(np.all(pad_to(dem, n) <= pad_to(plan, n)))


def build_book(recs: list[TraceRec], partition: list[tuple[str, ...]], params: Mode2Params) -> Book:
    """The book of one configuration, built from `recs` (the defense's training traces)."""
    if any(len(s) != params.K for s in partition):
        raise ValueError(f"every set must have K={params.K} sites")
    set_of = {site: i for i, s in enumerate(partition) for site in s}
    recs = [r for r in recs if r.site in set_of]
    dem = [trace_demand(r.trace, params.slot_s, params.d, params.cell_wire) for r in recs]
    kd = params.k_decide
    global_plan = pad_to(
        np.quantile(
            np.stack([pad_to(a, kd)[:, :kd] for a in dem]), params.quantile, axis=0, method="higher"
        ).astype(np.int64),
        kd,
    )
    assign: dict[int, str] = {}
    for si, members in enumerate(partition):
        for site in sorted(members):
            rows = sorted(
                (i for i, r in enumerate(recs) if r.site == site), key=lambda i: recs[i].trace_id
            )
            if len(rows) < params.P:
                raise ValueError(
                    f"{len(rows)} traces of one site can't fill P={params.P} templates"
                )
            order = np.random.default_rng(_site_seed(params.seed, si, site)).permutation(len(rows))
            for pos, o in enumerate(order):
                assign[rows[o]] = f"s{si}p{pos % params.P}"
    templates: dict[str, np.ndarray] = {}
    template_set: dict[str, int] = {}
    for si in range(len(partition)):
        for p in range(params.P):
            tid = f"s{si}p{p}"
            members = [i for i, t in assign.items() if t == tid]
            templates[tid] = quantile_plan([dem[i] for i in members], params.quantile)
            template_set[tid] = si
    keys = [(prefix_key(r.trace, global_plan[1], params), assign[i]) for i, r in enumerate(recs)]
    book = Book(params, global_plan, templates, template_set, keys)
    per_template = {}
    for tid in templates:
        members = [i for i, t in assign.items() if t == tid]
        full = [book.templates[tid]]
        dominated = sum(_dominated(dem[i], full[0]) for i in members)
        per_template[tid] = {
            "set": template_set[tid],
            "n_traces": len(members),
            "slots": int(templates[tid].shape[1]),
            "cells": {"up": int(full[0][0].sum()), "down": int(full[0][1].sum())},
            "dominated_share": dominated / len(members),  # in every slot, from slot 0
        }
    book.stats = {
        "n_training_traces": len(recs),
        "global_cells": {"up": int(global_plan[0].sum()), "down": int(global_plan[1].sum())},
        "trie": {"keys": len(book.trie), "nodes": sum(1 for _ in book.trie.nodes())},
        "templates": per_template,
    }
    return book


def book_doc(book: Book, cid: str, provenance: dict[str, Any]) -> dict[str, Any]:
    """`artifacts/mode2/templates_<config_id>.json` (no site names: sets by index)."""
    return {
        "provenance": provenance,
        "config_id": cid,
        "algo": MODE2_ALGO,
        "params": book.params.model_dump(mode="json"),
        "global": {"up": book.global_plan[0].tolist(), "down": book.global_plan[1].tolist()},
        "templates": {
            tid: {"set": book.template_set[tid], "up": a[0].tolist(), "down": a[1].tolist()}
            for tid, a in book.templates.items()
        },
        "trie_keys": [[list(k), tid] for k, tid in book.keys],
        "stats": book.stats,
    }


def load_book(path: Path) -> Book:
    doc = json.loads(path.read_text(encoding="utf-8"))
    params = Mode2Params.model_validate(doc["params"])
    g = np.array([doc["global"]["up"], doc["global"]["down"]], dtype=np.int64)
    templates = {
        tid: np.array([t["up"], t["down"]], dtype=np.int64) for tid, t in doc["templates"].items()
    }
    keys = [(tuple(k), tid) for k, tid in doc["trie_keys"]]
    sets = {tid: int(t["set"]) for tid, t in doc["templates"].items()}
    book = Book(params, g, templates, sets, keys)
    book.stats = doc.get("stats", {})
    return book


def write_book(book: Book, out_dir: Path, data_selector: dict, data_hash: str) -> Path:
    cid = config_id(book.params, data_hash)
    prov = {
        "artifact": "mode2-templates",
        "created_at": utc_now(),
        "git_sha": git_sha(),
        "data_selector": data_selector,
        "data_hash": data_hash,
        "seeds": {"mode2": book.params.seed},
    }
    path = out_dir / f"templates_{cid}.json"
    write_json(path, book_doc(book, cid, prov))
    return path
