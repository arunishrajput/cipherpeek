"""Exp 2 end to end on synthetic m0 + "Mode 1" (padded) datasets: outputs exist, provenance names
both datasets, drop/rebound follow from the measured means, overhead is computed per site, and a
second run reproduces the JSON (except timestamps)."""

import json

import pytest
from model_fakes import make_dataset, small_models_config

from cipherpeek.eval import exp2
from cipherpeek.eval.config import Exp2Config, load_experiments_config

TAG = "m1-0123abcd"


def cfg() -> Exp2Config:
    base = load_experiments_config().exp2.model_dump()
    base["baseline"]["env"] = base["defended"]["env"] = "test-env"
    base["defended"]["mode_tag"] = TAG
    return Exp2Config.model_validate(base)


def strip(doc: dict) -> dict:
    out = json.loads(json.dumps(doc))
    for k in ("created_at", "git_sha"):
        out["provenance"].pop(k, None)
    return out


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory):
    root = tmp_path_factory.mktemp("exp2")
    data = root / "data"
    make_dataset(data, n_monitored=4, n_unmonitored=0, rounds=5, visits=3)
    make_dataset(
        data,
        n_monitored=4,
        n_unmonitored=0,
        rounds=5,
        visits=3,
        seed=1,
        mode_tag=TAG,
        pad_to=(534, 1046, 1448),
    )
    kw = {"data": data, "cache": root / "cache"}
    a = exp2.run(cfg(), small_models_config(), out_dir=root / "a", **kw)
    b = exp2.run(cfg(), small_models_config(n_jobs=2), out_dir=root / "b", **kw)
    return root, a, b


def test_outputs_and_provenance(run) -> None:
    root, a, _ = run
    for name in [
        "metrics.json",
        "accuracy_drop_rebound.png",
        "importance_shift.png",
        "overhead_m1.json",
        "feature_importance_rf.json",
        "feature_importance_xgb.json",
    ]:
        assert (root / "a" / name).exists(), name
    p = a["provenance"]
    assert p["experiment"] == "exp2" and p["label"] == "LIVE"
    assert p["data_selector"]["mode_tag"] == TAG and p["baseline_selector"]["mode_tag"] == "m0"
    assert p["data_hash"] != p["baseline_data_hash"]
    assert a["chance_top1"] == 0.25 and a["rounds"]["m1"] == [f"r0{i}" for i in range(1, 6)]


def test_drop_and_rebound_come_from_the_measured_means(run) -> None:
    _, a, _ = run
    for algo, r in a["results"].items():
        assert len(r["m0_loro"]["folds"]) == len(r["aware"]["folds"]) == 5
        assert [x["round"] for x in r["zero_shot"]["rounds"]] == a["rounds"]["m1"]
        m0, zero, aware = (r[k]["mean"]["top1"] for k in ("m0_loro", "zero_shot", "aware"))
        assert r["drop_top1"] == pytest.approx(m0 - zero)
        assert r["rebound_top1"] == pytest.approx(aware - zero)
        assert len(r["zero_shot"]["confusion"]) == 4
        assert len(r["controls"]["shuffled_labels_aware"]["folds"]) == 5
        groups = a["importance_groups"][algo]
        assert sum(groups["m0"].values()) == pytest.approx(1.0)
        assert sum(groups["m1"].values()) == pytest.approx(1.0)


def test_overhead_per_site(run) -> None:
    root, a, _ = run
    o = json.loads((root / "a" / "overhead_m1.json").read_text())
    assert set(o["sites"]) == {"s00", "s01", "s02", "s03"}
    assert o["provenance"]["n_traces"] == {"m0": 60, "m1": 60}
    assert all(v["bo_total"] is not None for v in o["sites"].values())
    assert o["summary"]["framing_bo_m1"]["mean_over_sites"] > 0  # padding counted
    assert "drift" in o["caveat"] and a["overhead_summary"] == o["summary"]


def test_reproducible(run) -> None:
    root, a, b = run
    assert strip(a) | {"figures": None, "files": None} == strip(b) | {
        "figures": None,
        "files": None,
    }
    oa = json.loads((root / "a" / "overhead_m1.json").read_text())
    ob = json.loads((root / "b" / "overhead_m1.json").read_text())
    assert oa == ob


def test_mismatched_site_sets_are_refused(tmp_path) -> None:
    data = tmp_path / "data"
    make_dataset(data, n_monitored=4, n_unmonitored=0, rounds=5, visits=2)
    make_dataset(data, n_monitored=3, n_unmonitored=0, rounds=5, visits=2, mode_tag=TAG)
    with pytest.raises(ValueError, match="same monitored sites"):
        exp2.run(cfg(), small_models_config(), out_dir=tmp_path / "o", data=data)
