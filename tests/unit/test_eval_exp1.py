"""Exp 1 end to end on a synthetic dataset: outputs exist, provenance is complete, a second run
reproduces the JSON (except timestamps)."""

import json

import pytest
from model_fakes import make_dataset, small_models_config

from cipherpeek.eval import exp1
from cipherpeek.eval.config import load_experiments_config


def cfg():
    base = load_experiments_config().exp1.model_dump()
    base["selector"]["env"] = "test-env"
    return type(load_experiments_config().exp1).model_validate(base)


def strip(report: dict) -> dict:
    out = json.loads(json.dumps(report))
    for k in ("created_at", "git_sha"):
        out["provenance"].pop(k)
    return out


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory):
    root = tmp_path_factory.mktemp("exp1")
    make_dataset(root / "data", n_monitored=4, n_unmonitored=0, rounds=5, visits=3)
    kw = {"data": root / "data", "cache": root / "cache"}
    a = exp1.run(cfg(), small_models_config(), out_dir=root / "a", **kw)
    b = exp1.run(cfg(), small_models_config(n_jobs=2), out_dir=root / "b", **kw)
    return root, a, b


def test_outputs_and_provenance(run) -> None:
    root, a, _ = run
    for name in [
        "metrics.json",
        "confusion_rf.png",
        "confusion_xgb.png",
        "feature_importance_rf.png",
        "feature_importance_rf.json",
        "feature_importance_xgb.png",
        "feature_importance_xgb.json",
    ]:
        assert (root / "a" / name).exists(), name
    p = a["provenance"]
    assert p["experiment"] == "exp1" and p["label"] == "LIVE"
    assert set(p) >= {"data_selector", "data_hash", "versions", "seeds", "git_sha", "created_at"}
    assert set(a["results"]) == {"rf", "xgb"}
    assert set(a["results"]["rf"]) == {"full", "no_timing", "early"}
    r = a["results"]["xgb"]["no_timing"]
    assert "timing" not in r["feature_groups"] and len(r["folds"]) == 5
    assert a["results"]["rf"]["early"]["truncate_n"] == small_models_config().early_n
    assert len(a["confusion"]["rf"]["matrix"]) == 4
    ctrl = a["controls"]["shuffled_labels"]
    assert ctrl["chance_top1"] == 0.25 and len(ctrl["rf"]["folds"]) == 5
    assert 0.0 <= ctrl["xgb"]["mean"]["top1"] <= 1.0
    imp = json.loads((root / "a" / "feature_importance_rf.json").read_text())
    assert sum(f["mean"] for f in imp["features"]) == pytest.approx(1.0)


def test_second_run_reproduces_the_json(run) -> None:
    _, a, b = run
    sa, sb = strip(a), strip(b)
    sa.pop("figures"), sb.pop("figures"), sa.pop("files"), sb.pop("files")
    assert sa == sb
