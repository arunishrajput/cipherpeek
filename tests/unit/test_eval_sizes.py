"""Task 7.6 histogram on synthetic data: bucket shares per direction, provenance for both sets."""

from model_fakes import make_dataset

from cipherpeek.eval import sizes
from cipherpeek.eval.config import SizeHistConfig, load_experiments_config

TAG = "m1-0123abcd"


def test_counts_on_and_off_the_buckets(tmp_path) -> None:
    data = tmp_path / "data"
    make_dataset(data, n_monitored=3, n_unmonitored=1, rounds=1, visits=2)
    make_dataset(
        data,
        n_monitored=3,
        n_unmonitored=1,
        rounds=1,
        visits=2,
        seed=1,
        mode_tag=TAG,
        pad_to=(534, 1046, 1448),
    )
    base = load_experiments_config().size_hist.model_dump()
    base["baseline"]["env"] = base["defended"]["env"] = "test-env"
    base["defended"]["mode_tag"] = TAG
    rep = sizes.run(SizeHistConfig.model_validate(base), data=data, out_dir=tmp_path / "out")
    assert rep["bucket_packet_lengths"] == [534, 1046, 1448]
    for d in ("up", "down"):
        m0, m1 = rep["directions"][d]["m0"], rep["directions"][d]["m1"]
        assert m1["on_bucket_share"] == 1.0 and not m1["top_off_bucket"]  # every length padded
        assert m0["on_bucket_share"] < 1.0 and m0["top_off_bucket"]
        assert sum(m1["per_bucket"].values()) == m1["packets"]
    assert rep["provenance"]["n_traces"] == {"m0": 8, "m1": 8}
    assert (tmp_path / "out" / "mode1_size_hist.png").exists()
    assert (tmp_path / "out" / "mode1_size_hist.json").exists()
