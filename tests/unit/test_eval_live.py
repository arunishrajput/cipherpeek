"""Tasks 5.6–5.7: the parity evaluation (live models on parity traces) and the live end-to-end
check's matching, counting and latency summary (pure parts; the browsing itself is live)."""

import json
from pathlib import Path

import numpy as np
import pytest
from inference_fakes import Registry, build_registry, obs_cfg
from model_fakes import record, site_trace

from cipherpeek.collector.demo import DemoVisit
from cipherpeek.common import index
from cipherpeek.common.tracestore import write_trace
from cipherpeek.eval import live_e2e, parity
from cipherpeek.eval.config import load_experiments_config
from cipherpeek.models import registry


@pytest.fixture(scope="module")
def reg(tmp_path_factory: pytest.TempPathFactory) -> Registry:
    tmp = tmp_path_factory.mktemp("live")
    return build_registry(tmp, obs_cfg(tmp))


def add_parity(reg: Registry, headless: bool, k_shift: int = 0, n: int = 2) -> None:
    """Parity lines for the monitored sites; k_shift > 0 makes traces look like another site."""
    rng = np.random.default_rng(7 + headless)
    with index.index_path(reg.data).open("a", encoding="utf-8") as fh:
        for k in range(3):
            for v in range(n):
                tr = site_trace(rng, k + k_shift)
                r = record(
                    site_id=f"s{k:02d}",
                    kind="parity",
                    mode_tag="parity-m0",
                    round_id="r01" if headless else "r02",
                    slot=v + 1,
                    segmenter_version=reg.segmenter_version,
                    headless=headless,
                    n_packets=len(tr),
                    bytes_out=int(tr["length"][tr["direction"] == 1].sum()),
                    bytes_in=int(tr["length"][tr["direction"] == -1].sum()),
                )
                write_trace(index.trace_file(reg.data, r), tr)
                fh.write(r.model_dump_json() + "\n")


def test_parity_scores_both_groups_with_the_live_models(reg: Registry, tmp_path: Path) -> None:
    add_parity(reg, headless=True)
    add_parity(reg, headless=False)
    live_yaml = tmp_path / "live.yaml"
    registry.update_live_config(list(reg.live.models), live_yaml)
    base = load_experiments_config().parity
    cfg = type(base).model_validate(
        {**base.model_dump(), "selector": {"env": "test-env", "mode_tag": "parity-m0"}}
    )
    rep = parity.run(cfg, data=reg.data, live_path=live_yaml, root=reg.root, results=tmp_path)
    assert set(rep["results"]) == {"rf/final", "rf/early", "xgb/final", "xgb/early"}
    for groups in rep["results"].values():
        for g in ("headed", "headless"):
            r = groups[g]
            assert r["n"] == 6 and r["correct"] + r["wrong_site"] + r["unknown"] == 6
    assert rep["attempts"]["headed"]["ok"] == 6 and rep["provenance"]["n_traces"] == 12
    assert rep["models"]["rf/early"]["n"] == 50
    f = rep["flag_rule"]
    assert f["primary"] == "rf/final" and f["flagged"] == (f["drop"] > cfg.flag_drop)
    assert rep["references"]["rf/final"]["exp4_tpr_at_tau_mean"] is None  # no exp4 here
    med = rep["traffic"]["medians"]
    assert set(med) == {"headed", "headless", "m0_training"} and set(med["headed"]) == {
        "s00",
        "s01",
        "s02",
    }
    on_disk = json.loads((tmp_path / "phase5" / "parity_check.json").read_text())
    assert on_disk["provenance"]["label"] == "LIVE"
    assert on_disk["provenance"]["data_selector"]["kind"] == ["parity"]


# --- live e2e: matching and summaries ------------------------------------------------------------


def pred(seg: int, stage: str, label: str, unknown: bool = False, ms: float = 5.0) -> dict:
    return {
        "type": "prediction",
        "source": "live",
        "seg_id": seg,
        "stage": stage,
        "n_packets": 50 if stage == "early" else 900,
        "top3": [{"label": label, "p": 0.9}, {"label": "b", "p": 0.05}, {"label": "c", "p": 0.01}],
        "p_unmonitored": 0.01,
        "unknown": unknown,
        "latency_ms": ms,
        "cutoff_lag_ms": 300.0 if stage == "final" else None,
        "model_id": f"m-{stage}",
    }


def stream() -> list[tuple[float, dict]]:
    msgs = [
        {"type": "segment_start", "source": "live", "seg_id": 4, "t": 99.0},  # before the visit
        {"type": "segment_start", "source": "live", "seg_id": 5, "t": 100.5},
        pred(5, "early", "github"),
        {"type": "segment_end", "source": "live", "seg_id": 5, "kept": True, "n_packets": 900,
         "bytes_out": 1, "bytes_in": 2, "duration_s": 2.0, "end_reason": "gap", "cap_hit": False},
        pred(5, "final", "github", unknown=True, ms=7.0),
        {"type": "segment_start", "source": "replay", "seg_id": 6, "t": 101.0},  # not live
        {"type": "segment_start", "source": "live", "seg_id": 7, "t": 103.0},
        {"type": "segment_end", "source": "live", "seg_id": 7, "kept": False, "n_packets": 9,
         "bytes_out": 1, "bytes_in": 2, "duration_s": 0.1, "end_reason": "gap", "cap_hit": False},
    ]  # fmt: skip
    return [(0.0, m) for m in msgs]


def visit() -> DemoVisit:
    return DemoVisit("github", None, 200, 900.0, 100.0, 100.2, 101.0, 104.0, True, 3, "160")


def test_visit_segments_and_rows() -> None:
    segs = live_e2e.visit_segments(stream(), 100.0, 104.0)
    assert [s.seg_id for s in segs] == [5, 7]
    row = live_e2e.visit_row("github", visit(), segs)
    assert row["early"]["correct"] and row["early"]["top1_match"]
    assert row["final"]["unknown"] and not row["final"]["correct"] and row["final"]["in_top3"]
    assert row["segment"]["n_packets"] == 900
    assert row["extra_kept_segments"] == 0 and row["discarded_segments"] == 1
    c = live_e2e.counts([row], "final")
    assert c == {
        "n": 1,
        "correct": 0,
        "wrong_site": 0,
        "unknown": 1,
        "missing": 0,
        "top1_match": 1,
        "in_top3": 1,
    }
    missing = live_e2e.visit_row("wikipedia", visit(), [])
    assert missing["final"] is None and live_e2e.counts([missing], "early")["missing"] == 1


def test_latency_report_against_the_target() -> None:
    row = live_e2e.visit_row("github", visit(), live_e2e.visit_segments(stream(), 100.0, 104.0))
    lat = live_e2e.latency_report([row], 100.0)
    assert lat["stages"]["early"]["n"] == 1 and lat["stages"]["final"]["p50"] == 7.0
    assert lat["p95_within_target"] == {"early": True, "final": True}
    assert lat["cutoff_lag_ms"]["n"] == 1 and lat["cutoff_lag_ms"]["max"] == 300.0
    slow = live_e2e.latency_report([row], 6.0)
    assert slow["p95_within_target"] == {"early": True, "final": False}
    assert live_e2e.latency_report([], 100.0)["all"] is None
