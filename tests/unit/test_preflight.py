"""Preflight check logic (task 11.1): canned component answers -> PASS/WARN/FAIL."""

import json

import pytest

from cipherpeek.collector.config import load_sites
from cipherpeek.models.registry import LiveEntry
from cipherpeek.preflight import checks as C
from cipherpeek.preflight.config import load_preflight_config

pytestmark = pytest.mark.unit

ETHTOOL = """Features for eth1:
rx-checksumming: on
tx-checksumming: on
\ttx-checksum-ipv4: off [fixed]
scatter-gather: on
\ttx-scatter-gather: on
tcp-segmentation-offload: off
\ttx-tcp-segmentation: off
generic-segmentation-offload: off
generic-receive-offload: off
large-receive-offload: off [fixed]
"""
OFFLOADS = ("tcp-segmentation-offload", "generic-segmentation-offload", "generic-receive-offload")

E_M0 = LiveEntry(mode_tag="m0", attacker="baseline", algo="rf", final="f0", early="e0")
E_M1 = LiveEntry(mode_tag="m1-abc", attacker="aware", algo="rf", final="f1", early="e1")


def row(e: LiveEntry, **over) -> dict:
    r = {
        "mode_tag": e.mode_tag,
        "attacker": e.attacker,
        "algo": e.algo,
        "loaded": True,
        "active": False,
        "error": None,
        "final": {"model_id": e.final},
        "early": {"model_id": e.early},
    }
    return {**r, **over}


# --- config --------------------------------------------------------------------------------


def test_config_loads_and_matches_the_demo() -> None:
    cfg = load_preflight_config()
    sites = {s.id: s for s in load_sites().sites}
    assert sites[cfg.test_loads.site].kind == "monitored"
    assert [m.mode for m in cfg.test_loads.modes] == list(C.DEMO_MODES)
    assert cfg.test_loads.modes[0].attacker == "baseline"  # Mode 0 has no separate aware model
    assert cfg.playlists.check in cfg.playlists.required
    assert set(cfg.capture.ends) <= set(cfg.compose.services)


# --- docker --------------------------------------------------------------------------------


def test_parse_compose_ps_accepts_array_and_lines() -> None:
    rows = [{"Service": "client", "State": "running", "Health": "healthy"}]
    assert C.parse_compose_ps(json.dumps(rows)) == rows
    lines = "\n".join(json.dumps(r) for r in rows * 2)
    assert len(C.parse_compose_ps(lines)) == 2
    assert C.parse_compose_ps("  ") == []


def test_eval_compose() -> None:
    ok = {"State": "running", "Health": "healthy"}
    rows = [{"Service": s, **ok} for s in ("client", "exit", "observer")]
    assert C.eval_compose(rows, ["client", "exit", "observer"]).status == "PASS"
    rows[1] = {"Service": "exit", "State": "running", "Health": "starting"}
    c = C.eval_compose(rows[:2], ["client", "exit", "observer"])
    assert c.status == "FAIL"
    assert "exit: running/starting" in c.detail and "observer: not running" in c.detail


# --- capture interface ---------------------------------------------------------------------


def test_parse_iface_report_reads_top_level_features_only() -> None:
    r = C.parse_iface_report(f"iface=eth1\nmtu=1500\n{ETHTOOL}")
    assert r["iface"] == "eth1" and r["mtu"] == 1500
    assert r["features"]["generic-receive-offload"] == "off"
    assert r["features"]["large-receive-offload"] == "off"
    assert "tx-tcp-segmentation" not in r["features"]  # indented sub-feature


def test_eval_iface() -> None:
    good = C.parse_iface_report(f"iface=eth1\nmtu=1500\n{ETHTOOL}")
    assert C.eval_iface("client", good, 1500, OFFLOADS) == []
    gro_on = C.parse_iface_report(
        "iface=eth1\nmtu=9000\n"
        + ETHTOOL.replace("generic-receive-offload: off", "generic-receive-offload: on")
    )
    problems = C.eval_iface("exit", gro_on, 1500, OFFLOADS)
    assert any("MTU 9000" in p for p in problems)
    assert any("generic-receive-offload" in p for p in problems)
    assert C.eval_iface("exit", C.parse_iface_report("iface=\nmtu="), 1500, OFFLOADS)


def test_eval_observer_capture() -> None:
    good = {"capturing": True, "source": "live", "iface": "eth1", "capture": {"queue_drops": 0}}
    assert C.eval_observer_capture(good, "eth1") == []
    bad = {"capturing": False, "source": "replay", "iface": "eth0", "capture": {"queue_drops": 3}}
    assert len(C.eval_observer_capture(bad, "eth1")) == 4


# --- tunnel --------------------------------------------------------------------------------


def client_status(**over) -> dict:
    s = {
        "mode": 0,
        "mode_client": 0,
        "mode_exit": 0,
        "mode_tag": "m0",
        "synced": True,
        "supported_modes": [0, 1, 2],
        "variants": [
            {"mode": 1, "mode_tag": "m1-abc", "default": True},
            {"mode": 2, "mode_tag": "m2-def", "default": True},
            {"mode": 2, "mode_tag": "m2-xyz", "default": False},
        ],
        "tunnel": {"state": "connected"},
    }
    return {**s, **over}


def test_eval_tunnel() -> None:
    assert C.eval_tunnel(client_status(), ["m1-abc", "m2-def"]).status == "PASS"
    # an aware model trained on a non-default point: the mode button would switch elsewhere
    assert C.eval_tunnel(client_status(), ["m2-xyz"]).status == "FAIL"
    c = C.eval_tunnel(
        client_status(synced=False, supported_modes=[0, 1], tunnel={"state": "connecting"}), []
    )
    assert c.status == "FAIL"
    assert "connecting" in c.detail and "sync" in c.detail and "[2]" in c.detail


def test_aware_tags() -> None:
    assert C.aware_tags([E_M0, E_M1, E_M1]) == ["m1-abc"]


# --- models --------------------------------------------------------------------------------


def test_eval_models() -> None:
    ok = {"active": {"mode_tag": "m0", "attacker": "baseline", "algo": "rf"}}
    assert C.eval_models({**ok, "models": [row(E_M0), row(E_M1)]}, [E_M0, E_M1]).status == "PASS"
    stale = C.eval_models(
        {"models": [row(E_M0), row(E_M1, final={"model_id": "old"})]}, [E_M0, E_M1]
    )
    assert stale.status == "FAIL" and "make up" in stale.detail
    broken = C.eval_models({"models": [row(E_M0, loaded=False, error="boom")]}, [E_M0, E_M1])
    assert "not loaded: boom" in broken.detail and "m1-abc/aware/rf missing" in broken.detail
    extra = C.eval_models({"models": [row(E_M0), row(E_M1)]}, [E_M0])
    assert extra.status == "FAIL" and "not in configs/live.yaml" in extra.detail
    assert C.eval_models({"models": []}, []).status == "FAIL"


# --- host ----------------------------------------------------------------------------------


def test_eval_disk_and_power() -> None:
    assert C.eval_disk(20 * C.GB, 10).status == "PASS"
    assert C.eval_disk(5 * C.GB, 10).status == "FAIL"
    assert C.eval_power("Now drawing from 'AC Power'").status == "PASS"
    assert C.eval_power("Now drawing from 'Battery Power'").status == "WARN"
    assert C.eval_power(None).status == "SKIP"


def test_eval_console_snapshot() -> None:
    snap = {
        "observer_link": {"connected": True},
        "status": {"health": {"observer": {"ok": True}, "client": {"ok": False, "detail": "down"}}},
    }
    assert C.eval_console_snapshot(snap, ["observer"]) == []
    assert C.eval_console_snapshot(snap, ["observer", "client"]) == ["health bar: client down"]
    unlinked = {"observer_link": {"connected": False, "error": "refused"}, "status": {}}
    assert len(C.eval_console_snapshot(unlinked, ["models"])) == 2


# --- one judge visit on the console stream ------------------------------------------------


def pred(seg: int, label: str = "python", stage: str = "final", source: str = "live") -> dict:
    return {
        "type": "prediction",
        "source": source,
        "seg_id": seg,
        "stage": stage,
        "unknown": False,
        "top3": [{"label": label, "p": 0.9}],
    }


def test_visit_watch_takes_the_page_segment_not_the_after_load_one() -> None:
    w = C.VisitWatch("v1")
    for msg in (
        {"type": "visit", "visit": {"visit_id": "v1", "stage": "launching"}},
        {"type": "truth", "seg_id": 7, "ref": "v1", "kind": "monitored"},
        pred(7, stage="early"),
        {"type": "truth", "seg_id": 8, "ref": "v1", "kind": "after"},
        pred(8, "github"),
        {"type": "truth", "seg_id": 9, "ref": "other", "kind": "monitored"},
        pred(9, "rust"),
        pred(7, source="replay"),
    ):
        w.feed(msg)
    assert w.final() is None and not w.finished
    w.feed(pred(7))
    w.feed({"type": "visit", "visit": {"visit_id": "v1", "stage": "done"}})
    assert w.final()["seg_id"] == 7 and w.finished and w.error is None


def test_visit_watch_records_errors() -> None:
    w = C.VisitWatch("v1")
    w.feed({"type": "visit", "visit": {"visit_id": "v2", "stage": "error", "error": "x"}})
    assert not w.finished
    w.feed({"type": "visit", "visit": {"visit_id": "v1", "stage": "error", "error": "nav"}})
    assert w.finished and w.stage == "error" and w.error == "nav"


def test_describe_prediction() -> None:
    assert C.describe_prediction(pred(1), "python") == "python 90 % ✓"
    assert C.describe_prediction(pred(1, "arxiv"), "python") == "arxiv 90 % ✗ (truth python)"
    unknown = {**pred(1), "unknown": True}
    assert C.describe_prediction(unknown, "python") == "UNKNOWN (truth python)"
    assert C.describe_prediction(unknown, None) == "UNKNOWN"


def test_summary() -> None:
    p, w, f = (C.Check(n, s, "") for n, s in (("a", "PASS"), ("b", "WARN"), ("c", "FAIL")))
    assert C.summary([p]) == (True, "PASS")
    assert C.summary([p, w]) == (True, "PASS with warnings: b")
    assert C.summary([p, w, f])[0] is False


def test_replay_watch_ignores_the_previous_replay() -> None:
    w = C.ReplayWatch()
    seg = {"type": "segment_start", "source": "replay"}
    w.feed({**seg, "seg_id": 3})  # the old replay, before the switch
    w.feed(pred(3, source="replay"))
    assert w.pred is None
    w.feed({"type": "source", "source": "replay", "kind": "replay"})
    w.feed(pred(3, source="replay"))  # the old replay's open segment, finished by the switch
    assert w.pred is None
    w.feed({**seg, "seg_id": 4})
    w.feed({"type": "truth", "source": "replay", "seg_id": 4, "label": "github"})
    w.feed(pred(4, "github", stage="early", source="replay"))
    assert w.pred is None
    w.feed(pred(4, "github", source="replay"))
    assert w.pred["seg_id"] == 4 and w.truth() == "github"
