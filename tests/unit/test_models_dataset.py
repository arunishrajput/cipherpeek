"""Dataset loader (task 4.3): index selection, labels, data hash, feature cache."""

from pathlib import Path

import numpy as np
import pytest
from model_fakes import make_dataset, record

from cipherpeek.common import index
from cipherpeek.features import tabular
from cipherpeek.models import dataset as ds
from cipherpeek.models.config import load_models_config

MON = ds.Selector(env="test-env", mode_tag="m0", kinds=("monitored",))
BOTH = ds.Selector(env="test-env", mode_tag="m0", kinds=("monitored", "unmonitored"))


@pytest.fixture
def data(tmp_path: Path) -> Path:
    make_dataset(tmp_path / "data", n_monitored=3, n_unmonitored=2, rounds=2, visits=2)
    return tmp_path / "data"


def test_selects_ok_lines_of_the_selector(data: Path, tmp_path: Path) -> None:
    d = ds.load(MON, data=data, cache=tmp_path / "cache")
    assert len(d) == 3 * 2 * 2 and set(d.kinds) == {"monitored"}
    assert sorted(set(d.site_ids)) == ["s00", "s01", "s02"]
    assert sorted(set(d.rounds)) == ["r01", "r02"]
    assert d.X.shape == (12, len(tabular.FEATURE_NAMES))
    assert d.segmenter_version == "1-test" and d.feature_version == tabular.FEATURE_VERSION
    both = ds.load(BOTH, data=data, cache=tmp_path / "cache")
    assert len(both) == 12 + 2 * 2 * 2


def test_labels(data: Path, tmp_path: Path) -> None:
    both = ds.load(BOTH, data=data, cache=tmp_path / "cache")
    labels = both.labels(open_world=True)
    assert set(labels) == {"s00", "s01", "s02", ds.UNMONITORED}
    assert np.all((labels == ds.UNMONITORED) == (both.kinds == "unmonitored"))
    with pytest.raises(ValueError, match="monitored-only"):
        both.labels(open_world=False)


def test_data_hash_matches_the_index_hash(data: Path, tmp_path: Path) -> None:
    d = ds.load(MON, data=data, cache=tmp_path / "cache")
    recs = [
        r
        for r in index.select(index.read(index.index_path(data)), status="ok")
        if r.kind == "monitored"
    ]
    assert d.data_hash == index.data_hash(data, recs)
    assert d.provenance()["data_selector"] == {
        "env": "test-env",
        "mode_tag": "m0",
        "kind": ["monitored"],
        "status": "ok",
    }


def test_feature_cache_is_used_and_matches_fresh_extraction(data: Path, tmp_path: Path) -> None:
    cache = tmp_path / "cache"
    a = ds.load(MON, data=data, cache=cache)
    files = list((cache / tabular.FEATURE_VERSION).glob("*.parquet"))
    assert [f.name for f in files] == [f"{a.data_hash}.parquet"]
    b = ds.load(MON, data=data, cache=cache)
    fresh = ds.load(MON, data=data, use_cache=False)
    assert np.array_equal(a.X, b.X) and np.array_equal(a.X, fresh.X)


def test_truncated_features_are_cached_separately(data: Path, tmp_path: Path) -> None:
    n = load_models_config().early_n
    cache = tmp_path / "cache"
    early = ds.load(MON, data=data, cache=cache, truncate_n=n)
    full = ds.load(MON, data=data, cache=cache)
    assert (cache / tabular.FEATURE_VERSION / f"{early.data_hash}-n{n}.parquet").exists()
    i = tabular.FEATURE_NAMES.index("counts.n_total")
    assert np.all(early.X[:, i] == np.minimum(full.X[:, i], n))


def test_refuses_mixed_segmenter_versions_and_empty_selections(tmp_path: Path) -> None:
    data = tmp_path / "data"
    make_dataset(data, n_monitored=2, n_unmonitored=0, rounds=1, visits=1)
    with index.index_path(data).open("a") as fh:
        rec = record(site_id="s01", env="test-env", segmenter_version="2-other", n_packets=60)
        fh.write(rec.model_dump_json() + "\n")
    with pytest.raises(ValueError, match="segmenter versions"):
        ds.load(MON, data=data, use_cache=False)
    with pytest.raises(ValueError, match="no OK traces"):
        ds.load(ds.Selector("nope", "m0", ("monitored",)), data=data, use_cache=False)
    with pytest.raises(ValueError, match="kinds"):
        ds.Selector("e", "m0", ("calib",))
