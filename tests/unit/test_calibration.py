"""Network calibration (task 11.4): multi-env datasets, timing-free models, the held-out-round
evaluation and apply, on synthetic home + new-network data."""

from pathlib import Path

import numpy as np
import pytest
from model_fakes import make_dataset, small_models_config

from cipherpeek.calibration.config import CalibrationConfig, load_calibration_config
from cipherpeek.calibration.core import apply, collection_summary, evaluate_mode, fit, recommend
from cipherpeek.common import index
from cipherpeek.features import tabular
from cipherpeek.models import registry
from cipherpeek.models.dataset import KINDS, Selector, load
from cipherpeek.models.train import train_one

pytestmark = pytest.mark.unit

CFG = CalibrationConfig.model_validate(
    {
        "home_env": "home",
        "collect": {"modes": ["m0"], "rounds": 2, "visits": 2, "unmonitored_visits": 1},
        "fit": {"algo": "rf", "no_timing_groups": ["timing"], "min_gain": 0.05},
    }
)


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("calib")
    # 8 background sites: the home + office CV needs one group per round (5 + 2)
    make_dataset(root / "data", n_monitored=3, n_unmonitored=8, rounds=5, visits=2, env="home")
    make_dataset(
        root / "data", n_monitored=3, n_unmonitored=8, rounds=2, visits=2, env="office", seed=1
    )
    return root


def test_the_repo_config_matches_the_demo() -> None:
    from cipherpeek.console.acts import load_demo_config

    cfg = load_calibration_config()
    assert set(cfg.collect.modes) == {a.mode_tag for a in load_demo_config().acts}
    assert "timing" not in cfg.fit.kept_groups()
    assert cfg.collect.rounds >= 2  # one round is held out


def test_multi_env_selection_qualifies_rounds(world: Path) -> None:
    home = load(Selector("home", "m0", KINDS), world / "data", world / "cache")
    both = load(Selector("home+office", "m0", KINDS), world / "data", world / "cache")
    assert set(home.rounds) == {f"r{i:02d}" for i in range(1, 6)}  # single env: unchanged
    assert len(both) == len(home) + 3 * 2 * 2 + 8 * 2 * 2  # make_dataset: 2 background visits
    assert {"home/r01", "office/r02"} <= set(both.rounds)
    assert len(set(both.rounds)) == 7


def test_timing_free_model_takes_the_full_vector_and_has_its_own_id(world: Path) -> None:
    d = load(Selector("home", "m0", KINDS), world / "data", world / "cache")
    mcfg = small_models_config()
    model, meta = train_one(d, "rf", "final", mcfg)
    nt_model, nt_meta = train_one(d, "rf", "final", mcfg, CFG.fit.kept_groups())
    assert nt_meta["model_id"] != meta["model_id"]
    assert "feature_groups" not in meta and "timing" not in nt_meta["feature_groups"]
    proba = nt_model.predict_proba(d.X[:4])  # the observer's full feature vector
    assert proba.shape == (4, len(nt_meta["classes"]))
    timing = tabular.columns(["timing"])
    shifted = d.X[:4].copy()
    shifted[:, timing] += 1e6  # timing is ignored...
    assert np.allclose(nt_model.predict_proba(shifted), proba)


def test_evaluate_mode_scores_three_variants_on_the_held_out_round(world: Path) -> None:
    ev = evaluate_mode("m0", "office", CFG, small_models_config(), world / "data", world / "cache")
    assert ev["held_out_round"] == "office/r02"
    assert set(ev["variants"]) == {"home", "home_no_timing", "calibrated"}
    for res in ev["variants"].values():
        assert res["n_monitored"] == 3 * 2 and res["n_unmonitored"] == 8 * 2
        total = res["correct"] + res["unknown"] + res["wrong_site"]
        assert total == pytest.approx(1.0)
    home_n = ev["variants"]["home"]["n_train"]
    assert ev["variants"]["calibrated"]["n_train"] == home_n + 3 * 2 + 8 * 2  # + office r01


def test_one_new_round_is_not_evaluated(tmp_path: Path) -> None:
    make_dataset(tmp_path / "data", n_monitored=3, n_unmonitored=6, rounds=5, env="home")
    make_dataset(tmp_path / "data", n_monitored=3, n_unmonitored=6, rounds=1, env="office")
    ev = evaluate_mode("m0", "office", CFG, small_models_config(), tmp_path / "data", None)
    assert "skipped" in ev and "variants" not in ev


def test_recommend_is_a_rule_over_the_measured_rates() -> None:
    def ev(home: float, nt: float, cal: float) -> dict:
        v = {"home": home, "home_no_timing": nt, "calibrated": cal}
        return {"variants": {k: {"correct": c, "n_monitored": 10} for k, c in v.items()}}

    assert recommend({"m0": ev(0.5, 0.6, 0.9)})["variant"] == "calibrated"
    assert recommend({"m0": ev(0.9, 0.9, 0.9)})["variant"] == "home"  # ties: change nothing
    pooled = recommend({"m0": ev(0.5, 0.6, 0.4), "m1": ev(0.5, 0.6, 1.0)})
    assert pooled["variant"] == "calibrated" and pooled["pooled_correct"]["calibrated"] == 0.7
    assert recommend({"m0": {"skipped": "x"}})["variant"] is None
    # a gain below the margin keeps home: two traces of 108 are noise, not a reason to switch
    assert recommend({"m0": ev(0.86, 0.88, 0.85)}, min_gain=0.05)["variant"] == "home"
    assert recommend({"m0": ev(0.80, 0.90, 0.85)}, min_gain=0.05)["variant"] == "home_no_timing"


def test_collection_summary_counts_every_attempt(world: Path) -> None:
    recs = index.read(index.index_path(world / "data"))
    s = collection_summary(recs, "office", "m0")
    assert (
        s["ok"] == 3 * 2 * 2 + 8 * 2 * 2 and s["attempts"] == s["ok"] + 1
    )  # + the quarantined line
    assert s["rounds"] == ["r01", "r02"] and s["wall_s"] >= 0
    assert collection_summary(recs, "elsewhere", "m0") == {"attempts": 0}


def test_fit_writes_a_labelled_document(world: Path) -> None:
    doc = fit(
        "office", CFG, small_models_config(), world / "data", world / "cache", log=lambda _: None
    )
    assert doc["provenance"]["label"] == "LIVE"
    assert doc["provenance"]["data_selector"]["env"] == ["home", "office"]
    assert doc["recommendation"]["variant"] in ("home", "home_no_timing", "calibrated")
    assert doc["collection"]["total"]["attempts"] > 0


@pytest.mark.parametrize("variant", ["calibrated", "no-timing"])
def test_apply_registers_and_points_live_yaml_at_the_variant(world: Path, variant: str) -> None:
    live = world / f"live-{variant}.yaml"
    entries = apply(
        variant,
        CFG,
        small_models_config(),
        target="office",
        data=world / "data",
        log=lambda _: None,
        root=world / "models",
        live=live,
        cache=world / "cache",
    )
    assert [(e.mode_tag, e.attacker, e.algo) for e in entries] == [("m0", "baseline", "rf")]
    cfg = registry.load_live_config(live)
    meta = registry.read_meta(cfg.models[0].final, world / "models")
    assert (meta["data_selector"]["env"] == "home+office") == (variant == "calibrated")
    assert ("feature_groups" in meta) == (variant == "no-timing")
    with pytest.raises(ValueError):
        apply("calibrated", CFG, small_models_config(), target=None, live=live)
