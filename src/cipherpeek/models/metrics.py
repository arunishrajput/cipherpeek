"""Metrics (EXPERIMENTS §3). Pure functions of encoded labels and predicted probabilities.

Closed world (§3.1): top-k accuracy, macro-F1, row-normalised confusion matrix.

Open world (§3.2). The unknown rule: a trace is "unknown" if the argmax over all classes is
`unmonitored`, or the highest *monitored* probability is below τ. Otherwise the prediction is the
monitored site with the highest probability. So each trace gets a predicted site and a score
(that site's probability, or -inf when the argmax is `unmonitored`: unknown at every τ), and τ is
swept over the observed scores:
  * TPR       = monitored traces predicted as their correct site / all monitored traces
  * FPR       = unmonitored traces predicted as any monitored site / all unmonitored traces
  * precision = correct monitored predictions / all monitored predictions
                (a monitored trace predicted as the wrong site is a false positive)
  * AUPRC     = sum over thresholds (descending) of ΔTPR × precision (step-wise, the
                average-precision form); TPR can stay below 1, so the area can too
  * FPR@TPR   = the lowest FPR among thresholds reaching the target TPR (None if never reached)
  * operating τ = the threshold with the highest F1 = 2PR/(P+R); ties go to the higher τ
"""

from dataclasses import dataclass

import numpy as np
from sklearn.metrics import confusion_matrix as _confusion
from sklearn.metrics import f1_score


def top_k(y: np.ndarray, proba: np.ndarray, k: int) -> float:
    topk = np.argsort(-proba, axis=1, kind="stable")[:, :k]
    return float(np.mean(np.any(topk == y[:, None], axis=1)))


def macro_f1(y: np.ndarray, proba: np.ndarray, n_classes: int) -> float:
    return float(
        f1_score(y, proba.argmax(axis=1), average="macro", labels=range(n_classes), zero_division=0)
    )


def confusion(y: np.ndarray, proba: np.ndarray, n_classes: int) -> np.ndarray:
    """Row-normalised confusion matrix (rows: true class, columns: predicted)."""
    cm = _confusion(y, proba.argmax(axis=1), labels=range(n_classes)).astype(np.float64)
    rows = cm.sum(axis=1, keepdims=True)
    return np.divide(cm, rows, out=np.zeros_like(cm), where=rows > 0)


def closed_world(y: np.ndarray, proba: np.ndarray, n_classes: int) -> dict[str, float]:
    return {
        "top1": top_k(y, proba, 1),
        "top3": top_k(y, proba, 3),
        "macro_f1": macro_f1(y, proba, n_classes),
    }


# --- open world ----------------------------------------------------------------------------------


def ow_decision(proba: np.ndarray, unmon: int) -> tuple[np.ndarray, np.ndarray]:
    """(predicted monitored class, score) per trace; score is -inf where argmax is unmonitored."""
    masked = proba.copy()
    masked[:, unmon] = -np.inf
    pred = masked.argmax(axis=1)
    score = masked[np.arange(len(proba)), pred]
    score[proba.argmax(axis=1) == unmon] = -np.inf
    return pred, score


@dataclass(frozen=True)
class PRCurve:
    thresholds: np.ndarray  # descending; a trace is "monitored" when score >= threshold
    tpr: np.ndarray
    fpr: np.ndarray
    precision: np.ndarray
    n_monitored: int
    n_unmonitored: int

    def auprc(self) -> float:
        dtpr = np.diff(np.r_[0.0, self.tpr])
        return float(np.sum(dtpr * self.precision))

    def fpr_at_tpr(self, target: float) -> float | None:
        hit = np.flatnonzero(self.tpr >= target)
        return float(self.fpr[hit[0]]) if hit.size else None

    def max_tpr(self) -> float:
        return float(self.tpr.max()) if self.tpr.size else 0.0

    def best_f1(self) -> dict[str, float]:
        if not self.thresholds.size:
            raise ValueError("no trace is ever predicted monitored: no threshold to choose")
        p, r = self.precision, self.tpr
        f1 = np.divide(2 * p * r, p + r, out=np.zeros_like(p), where=(p + r) > 0)
        k = int(np.argmax(f1))
        return {
            "threshold": float(self.thresholds[k]),
            "f1": float(f1[k]),
            "precision": float(p[k]),
            "tpr": float(r[k]),
            "fpr": float(self.fpr[k]),
        }


def pr_curve(y: np.ndarray, proba: np.ndarray, unmon: int) -> PRCurve:
    pred, score = ow_decision(proba, unmon)
    is_mon = y != unmon
    correct = is_mon & (pred == y)
    finite = np.isfinite(score)
    order = np.argsort(-score[finite], kind="stable")
    s = score[finite][order]
    tp = np.cumsum(correct[finite][order])
    fp_unmon = np.cumsum(~is_mon[finite][order])
    npred = np.arange(1, s.size + 1)
    last = np.r_[s[1:] != s[:-1], True] if s.size else np.zeros(0, dtype=bool)
    n_mon, n_unmon = int(is_mon.sum()), int((~is_mon).sum())
    return PRCurve(
        thresholds=s[last],
        tpr=tp[last] / n_mon if n_mon else np.zeros(int(last.sum())),
        fpr=fp_unmon[last] / n_unmon if n_unmon else np.zeros(int(last.sum())),
        precision=tp[last] / npred[last],
        n_monitored=n_mon,
        n_unmonitored=n_unmon,
    )


def at_threshold(y: np.ndarray, proba: np.ndarray, unmon: int, tau: float) -> dict[str, float]:
    """Open-world metrics of the unknown rule at a fixed τ."""
    pred, score = ow_decision(proba, unmon)
    is_mon = y != unmon
    flagged = score >= tau
    tp = int(np.sum(flagged & is_mon & (pred == y)))
    npred = int(flagged.sum())
    n_mon, n_unmon = int(is_mon.sum()), int((~is_mon).sum())
    tpr = tp / n_mon if n_mon else 0.0
    precision = tp / npred if npred else 0.0
    return {
        "tpr": tpr,
        "fpr": int(np.sum(flagged & ~is_mon)) / n_unmon if n_unmon else 0.0,
        "precision": precision,
        "f1": 2 * precision * tpr / (precision + tpr) if precision + tpr else 0.0,
        "unknown_rate_monitored": float(np.mean(~flagged[is_mon])) if n_mon else 0.0,
    }
