"""Figures for `results/` (static PNGs, light surface). Colours are the dataviz reference palette:
text inks + recessive grid/axes, categorical slots in fixed order (never cycled), one-hue
sequential blues for magnitude. Every figure carries its data label (LIVE / SIMULATED / REPLAY)
as a corner badge (EXPERIMENTS §1.3, §6). The numbers drawn come from the experiment's JSON.
"""

from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402

INK, INK2, GRID, AXIS, SURFACE = "#191919", "#666666", "#e7e7e7", "#c2c2c2", "#ffffff"
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600"]  # categorical slots 1-4, in order
SEQ_BLUES = [
    "#ffffff",
    "#cce3fd",
    "#9dc8f7",
    "#6aabf1",
    "#338ced",
    "#2370cd",
    "#1757ac",
    "#0e3d7e",
]
BLUES = LinearSegmentedColormap.from_list("cpk_blues", SEQ_BLUES)
DPI = 150


def _style(ax: Any) -> None:
    ax.set_facecolor(SURFACE)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(AXIS)
    ax.tick_params(colors=INK2, labelsize=9)
    ax.xaxis.label.set_color(INK2)
    ax.yaxis.label.set_color(INK2)


def _badge(fig: Any, label: str) -> None:
    fig.text(
        0.995,
        0.995,
        label,
        ha="right",
        va="top",
        fontsize=9,
        fontweight="bold",
        color=SURFACE,
        bbox={"boxstyle": "round,pad=0.3", "facecolor": INK, "edgecolor": "none"},
    )


def _save(fig: Any, path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=DPI, facecolor=SURFACE)
    plt.close(fig)
    return str(path)


def confusion(
    matrix: np.ndarray, labels: list[str], title: str, subtitle: str, label: str, path: Path
) -> str:
    """Row-normalised confusion matrix; non-zero cells carry their percentage."""
    n = len(labels)
    size = 0.45 * n + 2.5
    fig, ax = plt.subplots(figsize=(size + 1.2, size))
    im = ax.imshow(matrix, cmap=BLUES, vmin=0, vmax=1)
    ax.set_xticks(range(n), labels, rotation=45, ha="right")
    ax.set_yticks(range(n), labels)
    ax.set_xlabel("predicted site")
    ax.set_ylabel("true site")
    for i in range(n):
        for j in range(n):
            v = matrix[i, j]
            if v >= 0.005:
                ax.text(
                    j,
                    i,
                    f"{100 * v:.0f}",
                    ha="center",
                    va="center",
                    fontsize=7,
                    color=SURFACE if v >= 0.55 else INK,
                )
    _style(ax)
    for side in ("left", "bottom"):
        ax.spines[side].set_visible(False)
    cbar = fig.colorbar(im, ax=ax, fraction=0.04, pad=0.02)
    cbar.set_label("share of the true site's traces", color=INK2, fontsize=9)
    cbar.ax.tick_params(colors=INK2, labelsize=8)
    cbar.outline.set_visible(False)
    ax.set_title(f"{title}\n{subtitle}", color=INK, fontsize=11, loc="left")
    fig.tight_layout()
    _badge(fig, label)
    return _save(fig, path)


def importance(
    names: list[str],
    mean: np.ndarray,
    std: np.ndarray,
    group_names: list[str],
    group_sums: np.ndarray,
    top_k: int,
    title: str,
    subtitle: str,
    label: str,
    path: Path,
) -> str:
    """Top-k features (mean ± std over folds) and the share per feature group."""
    order = np.argsort(-mean, kind="stable")[:top_k]
    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(11, 0.28 * top_k + 2), gridspec_kw={"width_ratios": [3, 2]}
    )
    y = np.arange(len(order))[::-1]
    ax1.barh(
        y,
        mean[order],
        xerr=std[order],
        color=SERIES[0],
        height=0.7,
        error_kw={"ecolor": INK2, "elinewidth": 1, "capsize": 0},
    )
    ax1.set_yticks(y, [names[i] for i in order], fontsize=8)
    ax1.set_xlabel("importance (normalised, mean ± std over folds)")
    ax1.grid(axis="x", color=GRID, linewidth=0.8)
    ax1.set_axisbelow(True)
    ax1.set_title(f"top {len(order)} features", color=INK2, fontsize=9, loc="left")
    g_order = np.argsort(-group_sums, kind="stable")
    yg = np.arange(len(g_order))[::-1]
    ax2.barh(yg, group_sums[g_order], color=SERIES[0], height=0.7)
    ax2.set_yticks(yg, [group_names[i] for i in g_order], fontsize=9)
    for yy, i in zip(yg, g_order, strict=True):
        ax2.text(
            group_sums[i], yy, f" {100 * group_sums[i]:.0f}%", va="center", fontsize=8, color=INK2
        )
    ax2.set_xlabel("share of total importance")
    ax2.grid(axis="x", color=GRID, linewidth=0.8)
    ax2.set_axisbelow(True)
    ax2.set_xlim(0, max(float(group_sums.max()) * 1.25, 0.05))
    ax2.set_title("per feature group", color=INK2, fontsize=9, loc="left")
    for ax in (ax1, ax2):
        _style(ax)
    fig.suptitle(f"{title}\n{subtitle}", color=INK, fontsize=11, x=0.01, ha="left")
    fig.tight_layout()
    _badge(fig, label)
    return _save(fig, path)


def pr_curves(
    curves: list[dict[str, Any]],
    tpr_target: float,
    title: str,
    subtitle: str,
    label: str,
    path: Path,
) -> str:
    """Precision vs TPR (recall) per series: {"name", "tpr", "precision"} each."""
    fig, ax = plt.subplots(figsize=(7, 5))
    ends = []
    for k, c in enumerate(curves):
        r = np.r_[0.0, c["tpr"]]
        p = np.r_[c["precision"][0] if len(c["precision"]) else 1.0, c["precision"]]
        ax.step(r, p, where="pre", color=SERIES[k], linewidth=2, label=c["name"])
        if len(c["tpr"]):
            ends.append((float(p[-1]), float(r[-1]), c["name"].split(" (")[0]))
    # Direct labels at the curve ends, nudged apart when two ends sit close together.
    last_y = None
    shift = 0
    for y, x, name in sorted(ends, reverse=True):
        shift = shift - 11 if last_y is not None and last_y - y < 0.04 else 0
        last_y = y
        ax.annotate(
            name,
            (x, y),
            xytext=(4, shift),
            textcoords="offset points",
            fontsize=8,
            color=INK2,
            va="center",
        )
    ax.axvline(tpr_target, color=AXIS, linewidth=1, linestyle="--")
    ax.text(tpr_target, 0.02, f" TPR {tpr_target:g}", color=INK2, fontsize=8, va="bottom")
    ax.set_xlim(0, 1.05)
    ax.set_ylim(0, 1.02)
    ax.set_xlabel("TPR (recall): monitored traces identified as their site")
    ax.set_ylabel("precision")
    ax.grid(color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    leg = ax.legend(frameon=False, fontsize=9, loc="lower left")
    for t in leg.get_texts():
        t.set_color(INK)
    _style(ax)
    ax.set_title(f"{title}\n{subtitle}", color=INK, fontsize=11, loc="left")
    fig.tight_layout()
    _badge(fig, label)
    return _save(fig, path)
