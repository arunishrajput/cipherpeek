"""Latency microbenchmark (task 4.9) on a synthetic dataset + registry."""

from pathlib import Path

from model_fakes import make_dataset, small_models_config

from cipherpeek.eval import latency
from cipherpeek.eval.config import LatencyConfig, load_experiments_config
from cipherpeek.models import registry
from cipherpeek.models.dataset import Selector
from cipherpeek.models.train import live_entries, train


def test_latency_report(tmp_path: Path) -> None:
    make_dataset(tmp_path / "data", n_monitored=3, n_unmonitored=5, rounds=5, visits=2)
    sel = Selector("test-env", "m0", ("monitored", "unmonitored"))
    kw = {"data": tmp_path / "data", "root": tmp_path / "models"}
    metas = train(sel, ["xgb"], small_models_config(), cache=tmp_path / "cache", **kw)
    registry.update_live_config(live_entries(metas), tmp_path / "live.yaml")
    base = load_experiments_config().latency.model_dump()
    base["selector"]["env"] = "test-env"
    rep = latency.run(
        LatencyConfig.model_validate(base),
        small_models_config(),
        out=tmp_path / "out.json",
        live_path=tmp_path / "live.yaml",
        **kw,
    )
    assert (tmp_path / "out.json").exists()
    assert [(r["algo"], r["stage"]) for r in rep["models"]] == [("xgb", "final"), ("xgb", "early")]
    for r in rep["models"]:
        assert r["n_traces"] == 3 * 5 * 2 + 5 * 5 * 2
        t = r["total_ms"]
        assert 0 < t["p50"] <= t["p95"] <= t["max"]
    assert rep["provenance"]["experiment"] == "latency" and "machine" in rep
    assert "node" not in rep["machine"]
