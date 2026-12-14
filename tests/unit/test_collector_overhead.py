"""Task 9.5b: the interleaved overhead run (EXPERIMENTS §3.4). Every monitored site × visit × mode
is shuffled within a round, the tunnel is put into each slot's mode before its visit, lines are
`kind: overhead` with `overhead-<tag>` mode tags, and a re-run resumes."""

from collections import Counter
from pathlib import Path

import pytest
from collector_fakes import outcome, session
from test_collector_run import site_cfg

from cipherpeek.collector import index
from cipherpeek.collector.overhead import collect_overhead, plan_overhead


class ModeAwareVisit:
    """Records the tunnel mode each visit ran in; fails the first attempt of `fail` slots."""

    def __init__(self, apis, fail: int = 0) -> None:
        self.apis, self.fail = apis, fail
        self.seen: list[tuple[str, str, int]] = []

    def __call__(self, launcher, apis, cfg, seg, site, env, mode_tag, round_id, _off, mode):
        assert self.apis.mode == mode, "the tunnel must be in the slot's mode"
        self.seen.append((site.id, mode_tag, mode))
        ok = self.fail <= 0
        self.fail -= 1
        return outcome(site.id, round_id, ok=ok, mode_tag=mode_tag)


def tags(s) -> list[str]:
    return ["m0", s.apis.policies[1].mode_tag]


def test_the_plan_interleaves_every_site_visit_and_mode() -> None:
    s = session(site_cfg(), Path("/nonexistent"))
    slots = plan_overhead(s.sites.sites, 1, 3, ["m0", "m1-0123abcd"], seed=7)
    monitored = [x.id for x in s.sites.sites if x.kind == "monitored"]
    assert len(slots) == len(monitored) * 3 * 2
    assert Counter(x.mode_tag for x in slots) == {
        "overhead-m0": len(monitored) * 3,
        "overhead-m1-0123abcd": len(monitored) * 3,
    }
    assert len({x.key for x in slots}) == len(slots)  # the same visit exists once per mode
    first_half = {x.mode_tag for x in slots[: len(slots) // 2]}
    assert len(first_half) == 2  # shuffled together, not mode after mode
    assert slots == plan_overhead(s.sites.sites, 1, 3, ["m0", "m1-0123abcd"], seed=7)


def test_overhead_run_switches_per_visit_labels_lines_and_resumes(tmp_path: Path) -> None:
    s = session(site_cfg(), tmp_path)
    fake = ModeAwareVisit(s.apis, fail=1)
    res = collect_overhead(s, "home-wifi", tags(s), [1], 1, visit=fake)
    monitored = sum(1 for x in s.sites.sites if x.kind == "monitored")
    assert res.ok == monitored * 2 and res.attempts == monitored * 2 + 1
    recs = index.read(index.index_path(tmp_path))
    assert {r.kind for r in recs} == {"overhead"}
    assert {r.mode_tag for r in recs} == {f"overhead-{t}" for t in tags(s)}
    m1 = [r for r in recs if r.mode == 1]
    assert m1 and all(r.defense_config_id == tags(s)[1].split("-", 1)[1] for r in m1)
    assert all(r.defense_config_id is None for r in recs if r.mode == 0)
    assert len({m for _, _, m in fake.seen}) == 2 and len(s.apis.puts) >= 2
    again = collect_overhead(s, "home-wifi", tags(s), [1], 1, visit=fake)
    assert again.attempts == 0  # everything already OK


def test_overhead_needs_two_dataset_tags(tmp_path: Path) -> None:
    s = session(site_cfg(), tmp_path)
    for bad in (["m0"], ["m0", "m0"], ["m0", "pilot-m0"]):
        with pytest.raises(ValueError):
            collect_overhead(s, "home-wifi", bad, [1], 1, visit=ModeAwareVisit(s.apis))
