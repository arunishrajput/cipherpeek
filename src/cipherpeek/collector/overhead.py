"""The interleaved overhead run (task 9.5b, EXPERIMENTS §3.4): fair time overhead.

Network conditions drift between collection sessions, so comparing page-load times of datasets
collected hours apart mixes the defense's cost with drift (Exp 2's caveat). Here the modes
alternate within ONE session: every round gives each monitored site `visits` slots per mode, and
all of a round's slots (every site × visit × mode) are shuffled together with a fixed seed, so each
mode's visits are spread over the same stretch of time. The tunnel is switched live before each
visit (no restart).

Lines are `kind: overhead` and carry their own mode tags, `overhead-<tag>` (e.g. `overhead-m0`,
`overhead-m2-794bb4c0`), so they never enter a training selection. Resumable like `collect run`:
slots with an OK line are skipped on a re-run.
"""

import logging
import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from cipherpeek.collector import index
from cipherpeek.collector.config import Site
from cipherpeek.collector.plan import Slot, round_id, slot_states
from cipherpeek.collector.run import (
    RunSummary,
    Session,
    ensure_mode,
    execute,
    index_record,
    parse_mode_tag,
    write_defense_config,
)
from cipherpeek.collector.visit import VisitOutcome, run_visit

log = logging.getLogger("cipherpeek.collect")

PREFIX = "overhead-"
KIND = "overhead"
SEED_OFFSET = 900_000  # the overhead shuffle never repeats a dataset round's order


def overhead_tag(mode_tag: str) -> str:
    return PREFIX + mode_tag


def inner_tag(tag: str) -> str:
    if not tag.startswith(PREFIX):
        raise ValueError(f"not an overhead tag: {tag!r}")
    return tag[len(PREFIX) :]


@dataclass(frozen=True)
class ModeSlot(Slot):
    """A slot of one mode: the same (round, site, visit) exists once per mode."""

    mode_tag: str = ""  # overhead-<tag>

    @property
    def key(self) -> tuple[str, str, str, int]:  # type: ignore[override]
        return (self.mode_tag, self.round_id, self.site_id, self.slot)


def plan_overhead(
    sites: Sequence[Site], number: int, visits: int, mode_tags: Sequence[str], seed: int
) -> list[ModeSlot]:
    """Round `number`: every monitored site × visit × mode, shuffled together (seeded)."""
    rid = round_id(number)
    slots = [
        ModeSlot(rid, s.id, "monitored", k, overhead_tag(t))
        for s in sorted((x for x in sites if x.kind == "monitored"), key=lambda x: x.id)
        for k in range(1, visits + 1)
        for t in mode_tags
    ]
    random.Random(seed + SEED_OFFSET + number).shuffle(slots)
    return slots


def collect_overhead(
    s: Session,
    env: str,
    mode_tags: Sequence[str],
    rounds: Sequence[int],
    visits: int,
    visit: Callable[..., VisitOutcome] = run_visit,
) -> RunSummary:
    if len(set(mode_tags)) != len(mode_tags) or len(mode_tags) < 2:
        raise ValueError("give at least two different mode tags")
    targets = {t: parse_mode_tag(t) for t in mode_tags}
    for t, (mode, cid) in targets.items():
        if t.startswith(("pilot-", "parity-")):
            raise ValueError(f"use dataset mode tags (m0, m1-<cfg>, m2-<cfg>), not {t!r}")
        if cid is not None:
            write_defense_config(s.data, mode, cid)
    ipath = index.index_path(s.data)
    budget = 1 + s.cfg.quality.max_retries
    total = RunSummary()

    def prepare(slot: Slot) -> tuple[str, int]:
        assert isinstance(slot, ModeSlot)
        mode, cid = targets[inner_tag(slot.mode_tag)]
        s.target = (mode, cid)
        ensure_mode(s.apis, mode, cid)
        return slot.mode_tag, mode

    def record(slot: Slot, attempt: int, o: VisitOutcome, v) -> None:
        assert isinstance(slot, ModeSlot)
        rec = index_record(s, slot, attempt, o, v, env, slot.mode_tag, s.target[0], kind=KIND)
        index.append(ipath, rec)

    for n in rounds:
        rid = round_id(n)
        slots = plan_overhead(s.sites.sites, n, visits, mode_tags, s.cfg.rounds.seed)
        records = index.read(ipath)
        states = {
            (overhead_tag(t), *key): st
            for t in mode_tags
            for key, st in slot_states(records, env, overhead_tag(t)).items()
        }
        attempts = {k: st.attempts for k, st in states.items()}
        todo = [
            x
            for x in slots
            if not (states.get(x.key) and states[x.key].ok) and attempts.get(x.key, 0) < budget
        ]
        log.info(
            "overhead round %s (%s): %d slots over %d modes, %d to do",
            rid,
            env,
            len(slots),
            len(mode_tags),
            len(todo),
        )
        if not todo:
            continue
        res = execute(
            s,
            todo,
            attempts,
            dict.fromkeys((x.key for x in slots), budget),
            env,
            "",
            0,
            record,
            f"{rid} ",
            total.blocked,
            visit,
            prepare=prepare,
        )
        total.attempts += res.attempts
        total.ok += res.ok
        total.quarantined.update(res.quarantined)
        total.exhausted += res.exhausted
    return total


__all__ = ["KIND", "PREFIX", "ModeSlot", "collect_overhead", "overhead_tag", "plan_overhead"]
