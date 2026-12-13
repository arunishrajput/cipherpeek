"""Exp 3 SIMULATED helpers (tasks 8.9–8.10): set-level and within-set scores (EXPERIMENTS §3.3),
the Pareto front and the operating-point rule (EXPERIMENTS §4, ADR-007)."""

import numpy as np
import pytest

from cipherpeek.eval.config import load_experiments_config
from cipherpeek.eval.exp3_sim import _points, _set_scores, choose_points, pareto_front


def test_set_and_within_set_scores() -> None:
    # 4 classes in 2 sets: {0, 1} and {2, 3}
    sets = np.array([0, 0, 1, 1])
    y = np.array([0, 1, 2, 3])
    proba = np.array(
        [
            [0.6, 0.3, 0.1, 0.0],  # right
            [0.1, 0.2, 0.7, 0.0],  # wrong set; within its set, 1 > 0: right
            [0.0, 0.0, 0.4, 0.6],  # right set, wrong site
            [0.5, 0.0, 0.1, 0.4],  # wrong set; within its set, 3 > 2: right
        ]
    )
    s = _set_scores(y, proba, sets)
    assert s["top1"] == pytest.approx(0.25)
    assert s["set_level"] == pytest.approx(0.5)
    assert s["within_set"] == pytest.approx(0.75)


def point(name: str, bo: float, top1: float, delay: int = 250) -> dict:
    return {
        "name": name,
        "overhead": {"bo_total": bo},
        "privacy": {"top1": top1},
        "params": {"delay_ms": delay},
    }


def test_pareto_front_and_operating_points() -> None:
    pts = [
        point("a", 1.0, 0.9),
        point("b", 2.0, 0.5),
        point("c", 3.0, 0.45),
        point("d", 9.0, 0.2, delay=1000),
        point("dominated", 3.0, 0.8),
    ]
    front = pareto_front(pts)
    assert front == ["a", "b", "c", "d"]  # sorted by BO, the dominated point left out
    chosen = choose_points(pts, front, demo_max_delay_ms=500)
    assert chosen["lowest_bo"] == "a"
    assert chosen["knee"] == "b"  # farthest from the a-d line in scaled axes
    assert chosen["most_private_demo"] == "c"  # d has a 1000 ms budget, over the demo limit


def test_sweep_points_cover_the_grid_and_ablations() -> None:
    cfg = load_experiments_config().exp3_sim
    pts = _points(cfg)
    grid = [p for p in pts if p[2]]
    assert len(grid) == len(cfg.K) * len(cfg.P) * len(cfg.delay_ms) * len(cfg.quantile)
    assert len({p[0] for p in pts}) == len(pts)
    assert all(name.startswith("ablation-") for name, _, on_grid in pts if not on_grid)
