"""Collection rounds (task 3.6): the session every command shares, the slot scheduler, and
`collect run`, which writes one index line per attempt.

Scheduling: rounds run in order; within a round, slots follow the seeded plan, except that a slot
whose site was visited less than `min_site_gap_s` ago waits for the next eligible one. A failed
attempt goes to the back of its round's queue (so retries are spread out) until it has used
1 + max_retries attempts. A site with `site_block_after` failed attempts in a row is skipped for
the rest of the run and reported. Stack problems (InfraError) don't count as attempts: the runner
waits for the stack to be healthy again, or stops so the run can be resumed later.
"""

import contextlib
import datetime as dt
import logging
import time
from collections import Counter, deque
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from playwright.sync_api import sync_playwright

from cipherpeek.collector import index
from cipherpeek.collector.apis import Apis, InfraError
from cipherpeek.collector.browser import Launcher
from cipherpeek.collector.config import CollectorConfig, Site, SitesConfig, collector_version
from cipherpeek.collector.plan import Slot, pending, plan, round_id, round_number, slot_states
from cipherpeek.collector.quality import Verdict, judge
from cipherpeek.collector.visit import (
    Segmenter,
    VisitOutcome,
    clock_offset,
    place_trace,
    run_visit,
)

log = logging.getLogger("cipherpeek.collect")
# m1-<cfg> / m2-<cfg> arrive with their phases (P7, P9). pilot-m0: the P3 pilot, kept apart.
# parity-m0: the P5 headed-vs-headless parity check (ADR-011), kind `parity`, never trained on.
MODE_TAG_MODES = {"m0": 0, "pilot-m0": 0, "parity-m0": 0}


def mode_for_tag(mode_tag: str) -> int:
    if mode_tag in MODE_TAG_MODES:
        return MODE_TAG_MODES[mode_tag]
    raise ValueError(f"unsupported mode tag {mode_tag!r} (Phase 3 collects m0)")


@dataclass
class Session:
    cfg: CollectorConfig
    sites: SitesConfig
    launcher: Launcher
    apis: Apis
    seg: Segmenter
    clock_offset_s: float
    data: Path
    collector_version: str

    @property
    def chromium_version(self) -> str:
        assert self.launcher.preflight_result
        return self.launcher.preflight_result.chromium_version

    def site(self, site_id: str) -> Site:
        return self.sites.get(site_id)


@contextlib.contextmanager
def open_session(
    cfg: CollectorConfig, sites: SitesConfig, data: Path, headless: bool | None = None
) -> Iterator[Session]:
    """Stack healthy → browser preflight → segmenter parameters and clock offset from the
    observer. `headless` overrides the config (False: the headed demo browser, ADR-011)."""
    apis = Apis(cfg.endpoints)
    try:
        apis.wait_healthy(cfg.visit.infra_wait_max_s, 1.0)
        with sync_playwright() as pw:
            launcher = Launcher(cfg, pw, headless=headless)
            pre = launcher.preflight()
            seg = Segmenter.from_status(apis.observer_status())
            offset, rtt = clock_offset(apis)
            log.info(
                "session: chromium %s, collector %s, segmenter %s (idle gap %.2fs), "
                "observer clock offset %+.4fs (rtt %.4fs)",
                pre.chromium_version,
                collector_version(cfg),
                seg.version,
                seg.idle_gap_s,
                offset,
                rtt,
            )
            yield Session(cfg, sites, launcher, apis, seg, offset, data, collector_version(cfg))
    finally:
        apis.close()


# --- the scheduler ------------------------------------------------------------------------------

RecordFn = Callable[[Slot, int, VisitOutcome, Verdict], None]


@dataclass
class RunSummary:
    attempts: int = 0
    ok: int = 0
    quarantined: Counter = field(default_factory=Counter)
    exhausted: list[tuple] = field(default_factory=list)
    blocked: list[str] = field(default_factory=list)


def execute(
    s: Session,
    slots: Sequence[Slot],
    prior_attempts: dict[tuple, int],
    limits: dict[tuple, int],
    env: str,
    mode_tag: str,
    expected_mode: int,
    record: RecordFn,
    label: str = "",
    blocked: list[str] | None = None,
    visit: Callable[..., VisitOutcome] = run_visit,
) -> RunSummary:
    """Visit `slots`; a slot may be attempted until its attempt number reaches limits[key].
    `blocked` (shared across calls) collects sites skipped for the rest of the run."""
    cfg, q = s.cfg, s.cfg.quality
    queue: deque[Slot] = deque(slots)
    attempts = dict(prior_attempts)
    last_visit: dict[str, float] = {}
    streak: Counter = Counter()
    summary = RunSummary(blocked=blocked if blocked is not None else [])
    durations: list[float] = []
    started = time.monotonic()
    total = len(queue)

    while queue:
        slot = _next_eligible(queue, last_visit, cfg.rounds.min_site_gap_s, summary.blocked)
        if slot is None:
            continue
        site = s.site(slot.site_id)
        attempt = attempts.get(slot.key, 0) + 1
        t0 = time.monotonic()
        try:
            outcome = visit(
                s.launcher,
                s.apis,
                cfg,
                s.seg,
                site,
                env,
                mode_tag,
                slot.round_id,
                s.clock_offset_s,
                expected_mode,
            )
        except InfraError as exc:
            log.warning("stack problem (%s); waiting up to %.0fs", exc, cfg.visit.infra_wait_max_s)
            queue.appendleft(slot)
            s.apis.wait_healthy(cfg.visit.infra_wait_max_s, 1.0)  # raises: the run stops
            continue
        verdict = judge(outcome.observation(s.seg.idle_gap_s), q, cfg.visit.launch_tolerance_s)
        place_trace(s.data, outcome, verdict.ok)
        record(slot, attempt, outcome, verdict)
        attempts[slot.key] = attempt
        last_visit[site.id] = time.monotonic()
        durations.append(time.monotonic() - t0)
        summary.attempts += 1
        if verdict.ok:
            summary.ok += 1
            streak[site.id] = 0
        else:
            summary.quarantined[verdict.reason] += 1
            streak[site.id] += 1
            if attempt < limits[slot.key]:
                queue.append(slot)
            else:
                summary.exhausted.append(slot.key)
            if streak[site.id] >= q.site_block_after and site.id not in summary.blocked:
                summary.blocked.append(site.id)
                dropped = [x for x in queue if x.site_id == site.id]
                for x in dropped:
                    queue.remove(x)
                log.warning(
                    "site %s failed %d attempts in a row (last: %s): skipped for the rest of "
                    "this run (%d slots left undone)",
                    site.id,
                    streak[site.id],
                    verdict.reason,
                    len(dropped),
                )
        rec = outcome.record
        mean = sum(durations) / len(durations)
        log.info(
            "%s[%s %s#%d a%d] %s%s pkts=%s in=%s dur=%s load=%s | done %d/%d, queue %d, ETA %s",
            label,
            slot.round_id,
            slot.site_id,
            slot.slot,
            attempt,
            verdict.status,
            f"({verdict.reason})" if verdict.reason else "",
            rec.get("n_packets"),
            rec.get("bytes_in"),
            _fmt_s(rec.get("duration_s")),
            _fmt_s(None if outcome.t_load is None else outcome.t_load - outcome.t_nav),
            summary.ok,
            total,
            len(queue),
            _fmt_eta(mean * len(queue)),
        )
    log.info(
        "%sfinished: %d attempts, %d ok, quarantined %s, exhausted %d, blocked %s, %.0f min",
        label,
        summary.attempts,
        summary.ok,
        dict(summary.quarantined),
        len(summary.exhausted),
        summary.blocked,
        (time.monotonic() - started) / 60,
    )
    return summary


def _next_eligible(
    queue: deque[Slot], last_visit: dict[str, float], gap_s: float, blocked: list[str]
) -> Slot | None:
    """Pop the first slot whose site may be visited now; otherwise sleep until one may."""
    now = time.monotonic()
    wait = None
    for slot in list(queue):
        if slot.site_id in blocked:
            queue.remove(slot)
            continue
        ready_at = last_visit.get(slot.site_id, -1e18) + gap_s
        if ready_at <= now:
            queue.remove(slot)
            return slot
        wait = ready_at - now if wait is None else min(wait, ready_at - now)
    if wait is not None:
        time.sleep(min(wait, 5.0))
    return None


def _fmt_s(v: float | None) -> str:
    return "-" if v is None else f"{v:.2f}s"


def _fmt_eta(seconds: float) -> str:
    m = int(seconds // 60)
    return f"{m // 60}h{m % 60:02d}m" if m >= 60 else f"{m}m"


# --- collect run --------------------------------------------------------------------------------


def index_record(
    s: Session,
    slot: Slot,
    attempt: int,
    o: VisitOutcome,
    v: Verdict,
    env: str,
    mode_tag: str,
    mode: int,
    kind: str | None = None,
) -> index.IndexRecord:
    """`kind` overrides the site's own kind (e.g. `parity`)."""
    rec = o.record
    done = rec["state"] == "done"
    start_host = rec["started_at"] - o.clock_offset_s if rec.get("started_at") else None
    return index.IndexRecord(
        trace_id=o.trace.trace_id,
        site_id=slot.site_id,
        kind=kind or slot.kind,  # type: ignore[arg-type]  (IndexRecord validates it)
        mode_tag=mode_tag,
        mode=mode,
        defense_config_id=None,
        round_id=slot.round_id,
        slot=slot.slot,
        attempt=attempt,
        env=env,
        collected_at=dt.datetime.fromtimestamp(o.t_nav, dt.UTC).isoformat(timespec="seconds"),
        status="ok" if v.ok else "quarantined",
        reject_reason=v.reason,
        flags=list(v.flags),
        n_packets=int(rec["n_packets"] or 0) if done else 0,
        bytes_out=int(rec["bytes_out"] or 0) if done else 0,
        bytes_in=int(rec["bytes_in"] or 0) if done else 0,
        duration_s=rec["duration_s"] if done else None,
        cap_hit=bool(rec["cap_hit"]) if done else False,
        end_reason=rec["end_reason"] if done else None,
        page_load_ms=o.page_load_ms,
        load_event_s=None if o.t_load is None else round(o.t_load - o.t_nav, 4),
        start_offset_s=None if start_host is None else round(start_host - o.t_nav, 4),
        skipped_short=int(rec.get("skipped_short") or 0),
        http_status=o.http_status,
        final_host_ok=o.final_host_ok,
        nav_error=o.nav_error,
        captcha=o.captcha,
        consent=o.consent,
        chromium_version=o.chromium_version,
        collector_version=s.collector_version,
        segmenter_version=rec.get("segmenter_version") or s.seg.version,
        tunnel_counters=o.tunnel_counters,
        shaping_delay_ms=None,
        visit_s=round(o.t_done - o.t_launch, 3),
        headless=None if s.launcher is None else s.launcher.headless,
    )


def collect_run(
    s: Session,
    env: str,
    mode_tag: str,
    rounds: Sequence[int],
    visits: int,
    unmonitored_visits: int,
    retry_exhausted: bool = False,
    visit: Callable[..., VisitOutcome] = run_visit,
    kind: str | None = None,
) -> RunSummary:
    """`kind` labels every line of this run (e.g. `parity`) instead of each site's own kind."""
    mode = mode_for_tag(mode_tag)
    ipath = index.index_path(s.data)
    states = slot_states(index.read(ipath), env, mode_tag)
    budget = 1 + s.cfg.quality.max_retries
    full = plan(s.sites.sites, rounds, visits, unmonitored_visits, s.cfg.rounds.seed)
    total = RunSummary()
    for n in rounds:
        rid = round_id(n)
        round_slots = [x for x in full if x.round_id == rid]
        attempts = {k: st.attempts for k, st in states.items()}
        # --retry-exhausted: slots that used their budget get a fresh one on top of it.
        limits = {
            x.key: (attempts.get(x.key, 0) + budget if retry_exhausted else budget)
            for x in round_slots
        }
        todo = pending(round_slots, states, None if retry_exhausted else budget)
        done = sum(1 for x in round_slots if states.get(x.key) and states[x.key].ok)
        log.info(
            "round %s (%s): %d slots, %d already ok, %d to do",
            rid,
            env,
            len(round_slots),
            done,
            len(todo),
        )
        if not todo:
            continue

        def record(slot: Slot, attempt: int, o: VisitOutcome, v: Verdict) -> None:
            index.append(ipath, index_record(s, slot, attempt, o, v, env, mode_tag, mode, kind))

        res = execute(
            s, todo, attempts, limits, env, mode_tag, mode, record, f"{rid} ", total.blocked, visit
        )
        total.attempts += res.attempts
        total.ok += res.ok
        total.quarantined.update(res.quarantined)
        total.exhausted += res.exhausted
        states = slot_states(index.read(ipath), env, mode_tag)
    return total


def parse_rounds(first: int, count: int) -> list[int]:
    if first < 1 or count < 1:
        raise ValueError("rounds start at 1 and there is at least one")
    return list(range(first, first + count))


__all__ = ["collect_run", "execute", "open_session", "parse_rounds", "round_number"]
