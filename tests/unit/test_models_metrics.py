"""Metrics (EXPERIMENTS §3) on hand-computed examples."""

import numpy as np
import pytest

from cipherpeek.models import metrics as m

# classes: 0 = A, 1 = B, 2 = unmonitored
Y = np.array([0, 0, 1, 1, 2, 2])
P = np.array(
    [
        [0.9, 0.05, 0.05],  # A -> A, score 0.9 (correct)
        [0.2, 0.6, 0.2],  # A -> B, score 0.6 (wrong site)
        [0.1, 0.7, 0.2],  # B -> B, score 0.7 (correct)
        [0.1, 0.2, 0.7],  # B -> argmax unmonitored: unknown at every tau
        [0.5, 0.1, 0.4],  # U -> A, score 0.5 (false positive)
        [0.1, 0.1, 0.8],  # U -> unknown
    ]
)


def test_closed_world() -> None:
    y = np.array([0, 1, 2, 2])
    p = np.array([[0.6, 0.3, 0.1], [0.5, 0.4, 0.1], [0.1, 0.2, 0.7], [0.3, 0.5, 0.2]])
    assert m.top_k(y, p, 1) == 0.5
    assert m.top_k(y, p, 2) == 0.75
    assert m.top_k(y, p, 3) == 1.0
    cm = m.confusion(y, p, 3)
    assert cm.tolist() == [[1, 0, 0], [1, 0, 0], [0, 0.5, 0.5]]
    # F1 per class: A 2/3, B 0, C 2/3
    assert m.macro_f1(y, p, 3) == pytest.approx((2 / 3 + 0 + 2 / 3) / 3)


def test_ow_decision() -> None:
    pred, score = m.ow_decision(P, unmon=2)
    assert pred[[0, 1, 2, 4]].tolist() == [0, 1, 1, 0]
    assert score[[0, 1, 2, 4]].tolist() == [0.9, 0.6, 0.7, 0.5]
    assert np.isneginf(score[[3, 5]]).all()


def test_pr_curve_auprc_fpr_and_best_f1() -> None:
    c = m.pr_curve(Y, P, unmon=2)
    assert c.n_monitored == 4 and c.n_unmonitored == 2
    assert c.thresholds.tolist() == [0.9, 0.7, 0.6, 0.5]
    assert c.tpr.tolist() == [0.25, 0.5, 0.5, 0.5]
    assert c.fpr.tolist() == [0, 0, 0, 0.5]
    assert c.precision.tolist() == pytest.approx([1, 1, 2 / 3, 0.5])
    assert c.auprc() == pytest.approx(0.5)
    assert c.fpr_at_tpr(0.5) == 0.0
    assert c.fpr_at_tpr(0.9) is None and c.max_tpr() == 0.5
    best = c.best_f1()
    assert best["threshold"] == 0.7 and best["f1"] == pytest.approx(2 / 3)


def test_at_threshold_matches_the_curve() -> None:
    r = m.at_threshold(Y, P, unmon=2, tau=0.7)
    assert r == pytest.approx(
        {"tpr": 0.5, "fpr": 0.0, "precision": 1.0, "f1": 2 / 3, "unknown_rate_monitored": 0.5}
    )
    r = m.at_threshold(Y, P, unmon=2, tau=0.5)
    assert r["fpr"] == 0.5 and r["precision"] == 0.5
    assert m.at_threshold(Y, P, unmon=2, tau=0.95)["precision"] == 0.0


def test_tied_scores_form_one_threshold() -> None:
    y = np.array([0, 1])
    p = np.array([[0.8, 0.2], [0.8, 0.2]])  # classes: 0 = A, 1 = unmonitored
    c = m.pr_curve(y, p, unmon=1)
    assert c.thresholds.tolist() == [0.8]
    assert c.tpr.tolist() == [1.0] and c.fpr.tolist() == [1.0] and c.precision.tolist() == [0.5]


def test_no_monitored_predictions() -> None:
    y = np.array([0, 1])
    p = np.array([[0.1, 0.9], [0.2, 0.8]])
    c = m.pr_curve(y, p, unmon=1)
    assert c.auprc() == 0.0 and c.max_tpr() == 0.0 and c.fpr_at_tpr(0.9) is None
    with pytest.raises(ValueError, match="no threshold"):
        c.best_f1()
