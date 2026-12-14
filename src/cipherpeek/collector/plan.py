"""Slot planning and resume (DATASET.md §4). Pure functions.

A round gives every monitored site `visits` slots and every unmonitored site `unmonitored_visits`
slots, in an order shuffled per round with a fixed seed (round r uses seed + r). The plan depends
only on (sites, rounds, visits, seed), never on what is already collected, so a resumed run walks
the same order and skips slots that already have an OK attempt.
"""

import random
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from cipherpeek.collector.config import Kind, Site
from cipherpeek.collector.index import IndexRecord

ROUND_PREFIX = "r"


def round_id(n: int) -> str:
    return f"{ROUND_PREFIX}{n:02d}"


def round_number(rid: str) -> int:
    if not (rid.startswith(ROUND_PREFIX) and rid[1:].isdigit()):
        raise ValueError(f"not a round id: {rid!r}")
    return int(rid[1:])


@dataclass(frozen=True)
class Slot:
    round_id: str
    site_id: str
    kind: Kind
    slot: int  # 1-based visit number of this site within the round

    @property
    def key(self) -> tuple[str, str, int]:
        return (self.round_id, self.site_id, self.slot)


@dataclass(frozen=True)
class SlotState:
    ok: bool
    attempts: int


def plan_round(
    sites: Sequence[Site], number: int, visits: int, unmonitored_visits: int, seed: int
) -> list[Slot]:
    rid = round_id(number)
    slots = [
        Slot(rid, s.id, s.kind, k)
        for s in sorted(sites, key=lambda s: s.id)  # order of the YAML file doesn't matter
        for k in range(1, (visits if s.kind == "monitored" else unmonitored_visits) + 1)
    ]
    random.Random(seed + number).shuffle(slots)
    return slots


def plan(
    sites: Sequence[Site],
    rounds: Iterable[int],
    visits: int,
    unmonitored_visits: int,
    seed: int,
) -> list[Slot]:
    return [slot for n in rounds for slot in plan_round(sites, n, visits, unmonitored_visits, seed)]


OFFLINE = "offline"  # quality.REASONS: an attempt lost to an internet outage (P9)


def slot_states(records: Iterable[IndexRecord], env: str, mode_tag: str) -> dict[tuple, SlotState]:
    """OK-or-not and attempts per slot. Attempts lost to an outage (`offline`) don't count."""
    states: dict[tuple, SlotState] = {}
    for r in records:
        if r.env != env or r.mode_tag != mode_tag or r.reject_reason == OFFLINE:
            continue
        key = (r.round_id, r.site_id, r.slot)
        prev = states.get(key, SlotState(False, 0))
        states[key] = SlotState(prev.ok or r.status == "ok", prev.attempts + 1)
    return states


def pending(
    slots: Iterable[Slot], states: dict[tuple, SlotState], max_attempts: int | None
) -> list[Slot]:
    """Slots still to do: no OK attempt yet and (unless max_attempts is None) attempts left."""
    out = []
    for s in slots:
        st = states.get(s.key, SlotState(False, 0))
        if st.ok:
            continue
        if max_attempts is not None and st.attempts >= max_attempts:
            continue
        out.append(s)
    return out
