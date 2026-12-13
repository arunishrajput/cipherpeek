"""Provenance stamps for files written to `results/` (EXPERIMENTS.md §6, CLAUDE.md rule 2)."""

import datetime as dt
import json
import subprocess
from pathlib import Path
from typing import Any

from cipherpeek.common.paths import repo_root


def git_sha() -> str:
    """HEAD's sha, with "-dirty" if the working tree has uncommitted changes ("unknown" if none)."""

    def git(*args: str) -> str:
        out = subprocess.run(
            ["git", *args], capture_output=True, text=True, cwd=repo_root(), check=False
        )
        return out.stdout.strip() if out.returncode == 0 else ""

    sha = git("rev-parse", "HEAD") or "unknown"
    # Untracked files (e.g. a results file being regenerated) are not code changes.
    return sha + ("-dirty" if git("status", "--porcelain", "--untracked-files=no") else "")


def utc_now() -> str:
    return dt.datetime.now(dt.UTC).isoformat(timespec="seconds")


def run_id() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")
