"""Exp 4 end to end on a synthetic dataset: outputs, honest thresholds, reproducibility."""

import json

import pytest
from model_fakes import make_dataset, small_models_config

from cipherpeek.eval import exp4
from cipherpeek.eval.config import Exp4Config, load_experiments_config


def cfg() -> Exp4Config:
    base = load_experiments_config().exp4.model_dump()
    base["selector"]["env"] = "test-env"
    return Exp4Config.model_validate(base)


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory):
    root = tmp_path_factory.mktemp("exp4")
    make_dataset(root / "data", n_monitored=3, n_unmonitored=10, rounds=5, visits=3)
    kw = {"data": root / "data", "cache": root / "cache"}
    a = exp4.run(cfg(), small_models_config(), out_dir=root / "a", **kw)
    b = exp4.run(cfg(), small_models_config(n_jobs=2), out_dir=root / "b", **kw)
    return root, a, b


def test_outputs(run) -> None:
    root, a, _ = run
    for name in ["metrics.json", "pr_curve_rf.png", "pr_curve_xgb.png"]:
        assert (root / "a" / name).exists(), name
    assert a["provenance"]["experiment"] == "exp4" and "unmonitored" in a["classes"]
    assert sorted(set(a["unmonitored_groups"].values())) == [0, 1, 2, 3, 4]
    r = a["results"]["rf"]["full"]
    assert len(r["folds"]) == 5 and 0 <= r["pooled"]["auprc"] <= 1
    assert r["pooled"]["n_monitored"] == 3 * 5 * 3 and r["pooled"]["n_unmonitored"] == 10 * 5 * 2
    for f in r["folds"]:
        assert 0 <= f["threshold"] <= 1 and f["n_test_unmonitored"] == 2 * 5 * 2
    assert set(a["results"]["xgb"]) == {"full", "early"}
    for site, e in r["background_sites_flagged"].items():
        assert site.startswith("u") and 0 < e["flagged"] <= e["n"] == 2 * 5
        assert sum(e["as"].values()) == e["flagged"] and all(k.startswith("s") for k in e["as"])


def test_second_run_reproduces_the_json(run) -> None:
    _, a, b = run
    sa, sb = (json.loads(json.dumps(x)) for x in (a, b))
    for s in (sa, sb):
        s["provenance"].pop("created_at"), s["provenance"].pop("git_sha"), s.pop("figures")
    assert sa == sb
