"""configs/demo.yaml (tasks 11.3, 11.5): the acts and their replay playlists stay consistent with
the live models, the sites and the datasets they replay."""

import pytest
from pydantic import ValidationError

from cipherpeek.collector.config import load_sites
from cipherpeek.common.config import load_yaml
from cipherpeek.console.acts import DemoConfig, load_demo_config
from cipherpeek.models.registry import load_live_config

pytestmark = pytest.mark.unit


def test_every_act_has_its_live_model() -> None:
    cfg, live = load_demo_config(), load_live_config()
    pairs = {(e.mode_tag, e.attacker, e.algo) for e in live.models}
    for act in cfg.acts:
        tag = "m0" if act.attacker == "baseline" else act.mode_tag
        assert (tag, act.attacker, cfg.algo) in pairs, act.id


def test_acts_cover_the_three_acts_in_order() -> None:
    acts = load_demo_config().acts
    assert [a.mode for a in acts] == sorted(a.mode for a in acts)
    assert {a.mode for a in acts} == {0, 1, 2}
    assert {(a.mode, a.attacker) for a in acts if a.mode} == {
        (m, k) for m in (1, 2) for k in ("baseline", "aware")
    }


def test_playlists_replay_the_acts_own_configuration_on_monitored_sites() -> None:
    cfg = load_demo_config()
    monitored = {s.id for s in load_sites().sites if s.kind == "monitored"}
    for act in cfg.acts:
        spec = cfg.playlists.items[act.playlist]
        assert spec.mode_tag == f"overhead-{act.mode_tag}", act.id  # never trained on
        assert set(spec.sites) <= monitored


def test_inconsistent_acts_are_rejected() -> None:
    raw = load_yaml("demo")
    act = raw["acts"][0]
    for bad in (
        {**act, "playlist": "nope"},
        {**act, "mode_tag": "m1-62992b9a"},  # Mode 0 act with a Mode 1 tag
        {**act, "attacker": "aware"},  # Mode 0 has no aware model
    ):
        with pytest.raises(ValidationError):
            DemoConfig.model_validate({**raw, "acts": [bad]})
    with pytest.raises(ValidationError):
        DemoConfig.model_validate({**raw, "acts": [act, act]})
