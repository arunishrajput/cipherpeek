"""Exp 3 LIVE (task 9.6) end to end on synthetic m0 + "Mode 2" datasets: per point the attack
(set-level, within-set vs 1/K), BO vs m0, the sim-vs-live gap from a SIMULATED reference, a
reduced point labelled as such, a point without data reported missing (never estimated), and the
interleaved TO from `overhead` lines."""

import json
import shutil
from pathlib import Path

import pytest
import yaml
from model_fakes import make_dataset, small_models_config

from cipherpeek.collector import index
from cipherpeek.common.index import trace_file
from cipherpeek.eval import exp3
from cipherpeek.eval.config import Exp3Config

PRIMARY, REDUCED, MISSING = "K2-P1-D500-q1", "K2-P2-D500-q1", "K4-P1-D500-q1"
TAGS = {PRIMARY: "m2-0123abcd", REDUCED: "m2-89abcdef", MISSING: "m2-00000000"}
SETS = [["s00", "s01"], ["s02", "s03"]]


def write_refs(root: Path) -> tuple[Path, Path]:
    pts = root / "mode2_points.yaml"
    pts.write_text(
        yaml.safe_dump(
            {
                "primary": PRIMARY,
                "points": {
                    n: {"K": 2, "P": 1, "delay_ms": 500, "quantile": 1.0, "sets": SETS}
                    for n in TAGS
                },
            }
        )
    )
    sim = root / "pareto.json"
    point = {
        "name": PRIMARY,
        "config_id": "simcfg01",
        "on_grid": True,
        "strongest": "rf",
        "privacy": {"top1": 0.5, "set_level": 1.0, "within_set": 0.5},
        "privacy_std": {"top1": 0.0, "set_level": 0.0, "within_set": 0.0},
        "overhead": {
            "bo_total": 2.0,
            "to_sim": 0.01,
            "forced_cell_share": 0.0,
            "tail_cell_share": 0.0,
        },
    }
    sim.write_text(json.dumps({"points": [point], "front": [PRIMARY]}))
    return pts, sim


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory):
    root = tmp_path_factory.mktemp("exp3")
    data = root / "data"
    m0 = make_dataset(data, n_monitored=4, n_unmonitored=0, rounds=5, visits=3)
    make_dataset(data, 4, 0, rounds=5, visits=3, seed=1, mode_tag=TAGS[PRIMARY], pad_to=(1448,))
    make_dataset(data, 4, 0, rounds=3, visits=2, seed=2, mode_tag=TAGS[REDUCED], pad_to=(1448,))
    # the interleaved session: Mode 2 page loads take exactly twice as long as Mode 0's
    for r in m0[:24]:
        for tag, factor in (("m0", 1.0), (TAGS[PRIMARY], 2.0)):
            line = r.model_copy(
                update={
                    "kind": "overhead",
                    "mode_tag": f"overhead-{tag}",
                    "page_load_ms": r.page_load_ms * factor,
                }
            )
            dst = trace_file(data, line)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(trace_file(data, r), dst)
            index.append(index.index_path(data), line)
    pts, sim = write_refs(root)
    sel = {"env": "test-env", "kinds": ["monitored"]}
    cfg = Exp3Config.model_validate(
        {
            "baseline": {**sel, "mode_tag": "m0"},
            "points_file": str(pts),
            "points": {n: {**sel, "mode_tag": t} for n, t in TAGS.items()},
            "algos": ["rf", "xgb"],
            "sim": str(sim),
            "overhead": {"env": "test-env", "modes": ["m0", TAGS[PRIMARY]]},
        }
    )
    report = exp3.run(cfg, small_models_config(), out_dir=root / "out", data=data)
    return root, report


def test_outputs_labels_and_missing_points(run) -> None:
    root, report = run
    for name in [
        "metrics.json",
        "pareto_live_vs_sim.png",
        "within_set_vs_chance.png",
        f"confusion_{PRIMARY}.png",
    ]:
        assert (root / "out" / name).exists(), name
    assert report["provenance"]["label"] == "LIVE"
    assert set(report["points"]) == {PRIMARY, REDUCED} and MISSING in report["missing"]
    assert report["points"][PRIMARY]["label"] == "LIVE"
    assert report["points"][REDUCED]["label"] == "LIVE (reduced: 3 rounds)"
    assert report["points"][REDUCED]["rounds"] == ["r01", "r02", "r03"]


def test_point_metrics_and_sim_gap(run) -> None:
    _, report = run
    p = report["points"][PRIMARY]
    assert p["chance_within_set"] == 0.5 and p["strongest"] in ("rf", "xgb")
    for k in ("top1", "set_level", "within_set"):
        assert 0.0 <= p["privacy"][k] <= 1.0
        assert p["privacy"][k] == p["attack"][p["strongest"]]["mean"][k]
    bo = p["overhead_vs_m0"]["summary"]["bo_total"]["mean_over_sites"]
    assert bo > 0  # padded to 1448 B per packet: more bytes than m0
    gap = p["sim_vs_live_gap"]
    assert gap["top1"] == pytest.approx(p["privacy"]["top1"] - 0.5)
    assert gap["bo_total"] == pytest.approx(bo - 2.0)
    assert report["points"][REDUCED]["simulated"] is None  # not in the SIMULATED reference
    a = p["attack"][p["strongest"]]
    assert set(a["per_site"]) == {"s00", "s01", "s02", "s03"}
    assert len(a["confusion"]) == 4 and a["importance_groups"]
    assert set(p["mode2_live_per_site"]) == {"s00", "s01", "s02", "s03"}


def test_interleaved_to_is_relative_to_mode0_of_the_same_session(run) -> None:
    root, report = run
    to = report["overhead_interleaved"][TAGS[PRIMARY]]["to_page_load"]
    assert to["mean_over_sites"] == pytest.approx(1.0) and to["n_sites"] == 4
    doc = json.loads((root / "out" / "overhead_interleaved.json").read_text())
    assert doc["provenance"]["label"] == "LIVE"


def test_mode2_live_counts_cells_routing_and_holds() -> None:
    base = {"site_id": "s00", "cap_hit": False, "shaping_delay_ms": 300.0}
    view = {"cells": {"scheduled": 8, "forced": 1, "tail": 1}, "max_delay_ms": 120.0}

    class R:
        def __init__(self, template: str, held: int, cap: bool = False) -> None:
            self.__dict__.update(base)
            self.cap_hit, self.shaping_held_frames = cap, held
            self.mode2 = {"client": {**view, "template": template}, "exit": view}

    out = exp3.mode2_live([R("s0p0", 3), R("s1p0", 3, cap=True)], {"s00": 0})
    assert out["forced_cell_share"] == pytest.approx(4 / 40)
    assert out["tail_cell_share"] == pytest.approx(4 / 40)
    assert out["routed_to_own_set"] == 0.5 and out["cap_hit_share"] == 0.5
    assert out["max_hold_ms"] == 120.0 and out["mean_hold_ms_per_frame"] == 100.0
