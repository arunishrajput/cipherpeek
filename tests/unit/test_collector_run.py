"""The scheduler and `collect run` with a fake visit: retries, budgets, blocking, resume, index."""

import json
from collections import Counter
from pathlib import Path

import pytest
from collector_fakes import FakeApis, outcome, session

from cipherpeek.collector import index, run
from cipherpeek.collector.config import Site, SitesConfig
from cipherpeek.collector.plan import Slot, plan


def site_cfg() -> SitesConfig:
    def s(i: str, kind: str) -> Site:
        return Site(id=i, url=f"https://{i}.org/", kind=kind, group_hint="g", notes="")

    return SitesConfig(
        sites=(s("aa", "monitored"), s("bb", "monitored"), s("cc", "unmonitored")), spares=()
    )


class FakeVisit:
    """Fails a site's first `fail_first[site]` attempts, then succeeds."""

    def __init__(self, fail_first: dict[str, int] | None = None) -> None:
        self.fail_first = fail_first or {}
        self.calls: Counter = Counter()
        self.order: list[str] = []

    def __call__(self, launcher, apis, cfg, seg, site, env, mode_tag, round_id, *_):
        self.calls[site.id] += 1
        self.order.append(site.id)
        ok = self.calls[site.id] > self.fail_first.get(site.id, 0)
        return outcome(site.id, round_id, ok=ok, mode_tag=mode_tag)


def run_execute(tmp_path: Path, fake: FakeVisit, limit: int, block_after: int | None = None):
    s = session(site_cfg(), tmp_path)
    if block_after is not None:
        q = s.cfg.quality.model_copy(update={"site_block_after": block_after})
        s.cfg = s.cfg.model_copy(update={"quality": q})
    slots = plan(s.sites.sites, [1], 2, 1, seed=3)
    rows: list[tuple[Slot, int, bool]] = []

    def rec(slot, attempt, o, v):
        rows.append((slot, attempt, v.ok))

    limits = {x.key: limit for x in slots}
    res = run.execute(s, slots, {}, limits, "home-wifi", "m0", 0, rec, visit=fake)
    return res, rows, slots


def test_all_ok(tmp_path: Path) -> None:
    fake = FakeVisit()
    res, rows, slots = run_execute(tmp_path, fake, limit=3)
    assert res.ok == len(slots) == res.attempts and not res.quarantined
    assert [r[0] for r in rows] == slots  # no gap: plan order


def test_failed_attempts_are_retried_later_up_to_the_limit(tmp_path: Path) -> None:
    fake = FakeVisit({"aa": 1, "bb": 99})
    res, rows, slots = run_execute(tmp_path, fake, limit=3, block_after=99)
    aa = [r for r in rows if r[0].site_id == "aa"]
    assert [r[2] for r in aa][0] is False and all(r[2] for r in aa[1:])
    bb = [r for r in rows if r[0].site_id == "bb"]
    assert len(bb) == 2 * 3 and not any(r[2] for r in bb)  # 2 slots x 3 attempts, all failed
    assert sorted({r[1] for r in bb}) == [1, 2, 3]
    assert len(res.exhausted) == 2
    assert res.quarantined == {"too_small": 1 + 6}
    # A failed slot goes to the back of the queue, not straight back to the same site.
    first_fail = fake.order.index("aa")
    assert fake.order[first_fail + 1] != "aa" or len(slots) == 1


def test_a_site_failing_repeatedly_is_blocked(tmp_path: Path) -> None:
    fake = FakeVisit({"bb": 99})
    res, rows, _ = run_execute(tmp_path, fake, limit=3, block_after=2)
    assert res.blocked == ["bb"]
    assert fake.calls["bb"] == 2  # blocked right after the 2nd failure in a row
    assert res.ok == 3  # aa x2 + cc x1 still collected


def test_infra_errors_do_not_cost_attempts(tmp_path: Path) -> None:
    s = session(site_cfg(), tmp_path)
    slots = plan(s.sites.sites, [1], 1, 1, seed=3)
    calls = Counter()

    class Healthy:
        def wait_healthy(self, *_):
            return None

    s.apis = Healthy()  # type: ignore[assignment]

    def flaky(launcher, apis, cfg, seg, site, env, mode_tag, round_id, *_):
        calls[site.id] += 1
        if calls[site.id] == 1:
            raise run.InfraError("observer restarting")
        return outcome(site.id, round_id, mode_tag=mode_tag)

    attempts: list[int] = []
    res = run.execute(
        s,
        slots,
        {},
        {x.key: 1 for x in slots},
        "home-wifi",
        "m0",
        0,
        lambda slot, a, o, v: attempts.append(a),
        visit=flaky,
    )
    assert res.ok == len(slots) and attempts == [1] * len(slots)


def test_collect_run_writes_the_index_and_resumes(tmp_path: Path) -> None:
    fake = FakeVisit({"bb": 1})
    s = session(site_cfg(), tmp_path)
    res = run.collect_run(s, "home-wifi", "m0", [1, 2], 2, 1, visit=fake)
    recs = index.read(index.index_path(tmp_path))
    assert res.ok == 2 * (2 + 2 + 1) and len(recs) == res.attempts == res.ok + 1
    assert {r.round_id for r in recs} == {"r01", "r02"}
    assert all(r.mode_tag == "m0" and r.mode == 0 and r.env == "home-wifi" for r in recs)
    bad = [r for r in recs if r.status == "quarantined"]
    assert len(bad) == 1 and bad[0].reject_reason == "too_small" and bad[0].site_id == "bb"
    # Resume: everything is OK already, so nothing is visited again.
    before = sum(fake.calls.values())
    res2 = run.collect_run(s, "home-wifi", "m0", [1, 2], 2, 1, visit=fake)
    assert res2.attempts == 0 and sum(fake.calls.values()) == before
    # Adding a round later only visits the new round.
    res3 = run.collect_run(s, "home-wifi", "m0", [3], 2, 1, visit=fake)
    assert res3.ok == 5 and {r.round_id for r in index.read(index.index_path(tmp_path))} == {
        "r01",
        "r02",
        "r03",
    }


def test_unsupported_mode_tags_are_refused(tmp_path: Path) -> None:
    for tag in ("m9", "m1", "m1-XYZ", "m3-0123abcd", "m2-0123abcd", "pilot-m1"):
        with pytest.raises(ValueError):
            run.collect_run(session(site_cfg(), tmp_path), "home-wifi", tag, [1], 1, 1)


def test_mode_tags_name_the_mode_and_config() -> None:
    assert run.parse_mode_tag("m0") == run.parse_mode_tag("parity-m0") == (0, None)
    assert run.parse_mode_tag("m1-0123abcd") == run.parse_mode_tag("pilot-m1-0123abcd")
    assert run.parse_mode_tag("m1-0123abcd") == (1, "0123abcd")
    assert run.parse_mode_tag("m2-0123abcd") == run.parse_mode_tag("pilot-m2-0123abcd")
    assert run.parse_mode_tag("m2-0123abcd") == (2, "0123abcd")


def test_ensure_mode_selects_the_mode2_point_the_tag_names() -> None:
    from morph_fakes import toy_mode2

    from cipherpeek.tunnel.config import load_tunnel_config
    from cipherpeek.tunnel.policies import build

    a, b = toy_mode2(point="a"), toy_mode2(point="b")
    apis = FakeApis(build(load_tunnel_config(), mode2=[a, b]))
    assert run.ensure_mode(apis, 2, b.config_id)["mode_tag"] == b.mode_tag  # not the default
    assert run.ensure_mode(apis, 2, a.config_id)["mode_tag"] == a.mode_tag  # same mode, other point
    assert run.ensure_mode(apis, 2, a.config_id)["mode_tag"] == a.mode_tag
    assert apis.puts == [2, 2]  # already there the third time


def test_a_mode1_run_switches_the_tunnel_and_labels_every_line(tmp_path: Path) -> None:
    s = session(site_cfg(), tmp_path)
    tag = s.apis.policies[1].mode_tag
    cfg_id = tag.split("-", 1)[1]
    run.collect_run(s, "home-wifi", tag, [1], 1, 0, visit=FakeVisit({}))
    assert s.apis.puts == [1]  # switched once, live
    recs = index.read(index.index_path(tmp_path))
    assert recs and all(r.mode == 1 and r.mode_tag == tag for r in recs)
    assert all(r.defense_config_id == cfg_id for r in recs)
    doc = json.loads((tmp_path / "defense_configs" / f"{cfg_id}.json").read_text())
    assert doc["config_id"] == cfg_id and doc["mode"] == 1 and doc["params"]["buckets"]
    run.collect_run(s, "home-wifi", tag, [1], 1, 0, visit=FakeVisit({}))  # resume: same file ok
    assert s.apis.puts == [1]


def test_a_tag_whose_config_differs_from_the_tunnel_is_refused(tmp_path: Path) -> None:
    s = session(site_cfg(), tmp_path)
    with pytest.raises(run.TagMismatch):
        run.collect_run(s, "home-wifi", "m1-00000000", [1], 1, 0, visit=FakeVisit({}))
    assert not index.index_path(tmp_path).exists()


def test_parity_runs_label_every_line_and_record_the_browser_mode(tmp_path: Path) -> None:
    """Task 5.6 (ADR-011): parity lines carry kind=parity, their own mode tag and the browser
    mode, so they can never enter a training selection (kinds monitored/unmonitored, tag m0)."""
    import dataclasses
    from types import SimpleNamespace

    s = dataclasses.replace(session(site_cfg(), tmp_path), launcher=SimpleNamespace(headless=False))
    run.collect_run(s, "home-wifi", "parity-m0", [1], 1, 0, visit=FakeVisit({}), kind="parity")
    recs = index.read(index.index_path(tmp_path))
    assert recs and all(r.kind == "parity" and r.mode_tag == "parity-m0" for r in recs)
    assert all(r.headless is False and r.mode == 0 for r in recs)
    assert {r.site_id for r in recs} == {x.id for x in site_cfg().by_kind("monitored")}
    assert not index.select(recs, mode_tag="m0")


def test_an_outage_neither_uses_up_slots_nor_blocks_sites(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P9: net::ERR_SOCKS_CONNECTION_FAILED while this Mac can't reach the site either is an
    outage: the attempt is recorded as `offline`, the run waits for the internet, the slot is
    retried without losing an attempt, and the site is never blocked."""
    import dataclasses

    from cipherpeek.collector.plan import slot_states

    online = {"up": False}
    waits: list[str] = []
    monkeypatch.setattr(run, "reachable", lambda host, port, timeout: online["up"])

    def wait(host, port, timeout, poll, max_s) -> None:
        waits.append(host)
        online["up"] = len(waits) >= 8  # the internet comes back after 8 outage attempts

    monkeypatch.setattr(run, "wait_online", wait)

    class OutageVisit(FakeVisit):
        def __call__(self, *a):
            o = super().__call__(*a)
            if not online["up"]:
                return dataclasses.replace(o, nav_error="net::ERR_SOCKS_CONNECTION_FAILED")
            return o

    s = session(site_cfg(), tmp_path)
    res = run.collect_run(s, "home-wifi", "m0", [1], 1, 1, visit=OutageVisit({}))
    assert len(waits) == 8 and not res.blocked and not res.exhausted
    recs = index.read(index.index_path(tmp_path))
    offline = [r for r in recs if r.reject_reason == "offline"]
    assert len(offline) == 8 and all(r.status == "quarantined" for r in offline)
    states = slot_states(recs, "home-wifi", "m0")
    assert all(st.ok for st in states.values())
    assert all(st.attempts == 1 for st in states.values())  # outage attempts don't count
