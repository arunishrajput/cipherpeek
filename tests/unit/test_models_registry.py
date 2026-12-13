"""Registry + live mapping (task 4.6) and `train` (task 4.5) end to end on a synthetic dataset."""

from pathlib import Path

import numpy as np
import pytest
from model_fakes import SEG, make_dataset, small_models_config

from cipherpeek.features import tabular
from cipherpeek.models import registry
from cipherpeek.models.dataset import UNMONITORED, Selector
from cipherpeek.models.train import live_entries, train

SEL = Selector("test-env", "m0", ("monitored", "unmonitored"))


@pytest.fixture(scope="module")
def trained(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, list[dict]]:
    root = tmp_path_factory.mktemp("reg")
    make_dataset(root / "data", n_monitored=3, n_unmonitored=5, rounds=5, visits=2)
    metas = train(
        SEL,
        ["rf", "xgb"],
        small_models_config(),
        data=root / "data",
        cache=root / "cache",
        root=root / "models",
    )
    return root, metas


def test_train_registers_final_and_early_open_world_models(trained) -> None:
    root, metas = trained
    assert sorted((m["algo"], m["stage"]) for m in metas) == [
        ("rf", "early"),
        ("rf", "final"),
        ("xgb", "early"),
        ("xgb", "final"),
    ]
    early_n = small_models_config().early_n
    for m in metas:
        assert m["attacker"] == "baseline" and m["train_mode_tag"] == "m0"
        assert m["truncate_n"] == (early_n if m["stage"] == "early" else None)
        assert UNMONITORED in m["classes"] and len(m["classes"]) == 4
        assert 0.0 <= m["open_world"]["threshold"] <= 1.0
        assert m["versions"]["feature"] == tabular.FEATURE_VERSION
        assert m["versions"]["segmenter"] == SEG
        assert m["data_selector"] == SEL.as_dict() and len(m["data_hash"]) == 64
        assert m["feature_names"] == list(tabular.FEATURE_NAMES)
        model, meta = registry.load(m["model_id"], SEG, root=root / "models")
        assert meta == m
        X = np.zeros((2, len(tabular.FEATURE_NAMES)))
        assert model.predict_proba(X).shape == (2, 4)
    assert len(registry.list_models(root / "models")) == 4


def test_model_ids_are_deterministic(trained, tmp_path: Path) -> None:
    root, metas = trained
    again = train(
        SEL,
        ["xgb"],
        small_models_config(),
        data=root / "data",
        cache=root / "cache",
        root=tmp_path / "models",
    )
    want = {m["model_id"] for m in metas if m["algo"] == "xgb"}
    assert {m["model_id"] for m in again} == want


def test_load_refuses_version_mismatches(trained) -> None:
    root, metas = trained
    mid = metas[0]["model_id"]
    with pytest.raises(registry.RegistryError, match="segmenter"):
        registry.load(mid, "9-other", root=root / "models")
    with pytest.raises(registry.RegistryError, match="FEATURE_VERSION"):
        registry.load(mid, SEG, feature_version="0-old", root=root / "models")
    with pytest.raises(registry.RegistryError, match="not in the registry"):
        registry.load("nope", SEG, root=root / "models")


def test_live_mapping_round_trip_and_check(trained, tmp_path: Path) -> None:
    root, metas = trained
    path = tmp_path / "live.yaml"
    cfg = registry.update_live_config(live_entries(metas), path)
    assert [(e.algo, e.attacker) for e in cfg.models] == [("rf", "baseline"), ("xgb", "baseline")]
    assert path.read_text().startswith("# Live model mapping")
    loaded = registry.load_live_config(path)
    assert loaded == cfg
    e = loaded.entry("m0", "baseline", "xgb")
    assert registry.read_meta(e.early, root / "models")["stage"] == "early"
    rows = registry.check_live(loaded, SEG, root=root / "models")
    assert len(rows) == 4 and {r["stage"] for r in rows} == {"final", "early"}
    # updating one entry keeps the others
    other = registry.LiveEntry(mode_tag="m1-x", attacker="aware", algo="rf", final="a", early="b")
    cfg2 = registry.update_live_config([other], path)
    assert len(cfg2.models) == 3
    with pytest.raises(registry.RegistryError, match="no entry"):
        cfg2.entry("m2-x", "aware", "rf")
    with pytest.raises(registry.RegistryError):
        registry.check_live(cfg2, SEG, root=root / "models")  # "a" is not registered


def test_save_replaces_an_entry_atomically(tmp_path: Path) -> None:
    meta = {"model_id": "m0-baseline-rf-final-00000000", "classes": ["a"]}
    registry.save({"v": 1}, meta, tmp_path)
    registry.save({"v": 2}, meta, tmp_path)
    assert [p.name for p in tmp_path.iterdir()] == ["m0-baseline-rf-final-00000000"]
    assert registry.attacker_kind("m0") == "baseline" and registry.attacker_kind("m1-a") == "aware"
