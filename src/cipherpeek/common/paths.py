"""Filesystem locations. The repo root is found from this file (editable install on the host and
in the image), or from the `CIPHERPEEK_ROOT` environment variable when set."""

import os
from pathlib import Path

ROOT_ENV = "CIPHERPEEK_ROOT"


def repo_root() -> Path:
    override = os.environ.get(ROOT_ENV)
    if override:
        return Path(override).resolve()
    # src/cipherpeek/common/paths.py -> parents: common, cipherpeek, src, <repo>
    return Path(__file__).resolve().parents[3]


def configs_dir() -> Path:
    return repo_root() / "configs"


def resolve(path: str | Path) -> Path:
    """Resolve a repo-relative path (absolute paths pass through)."""
    p = Path(path)
    return p if p.is_absolute() else repo_root() / p


def data_dir() -> Path:
    """`data/` (gitignored): traces, quarantine, the collector's index."""
    return repo_root() / "data"


def artifacts_dir() -> Path:
    """`artifacts/` (gitignored): feature caches and the model registry."""
    return repo_root() / "artifacts"


def results_dir() -> Path:
    """`results/` (committed): metrics JSON and figures, each with a provenance block."""
    return repo_root() / "results"
