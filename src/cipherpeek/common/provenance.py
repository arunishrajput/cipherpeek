"""Provenance stamps for files written to `results/` (EXPERIMENTS.md §6, CLAUDE.md rule 2)."""

import datetime as dt
import json
import subprocess
from pathlib import Path
from typing import Any

from cipherpeek.common.paths import repo_root

# Outputs the harness regenerates. Changes to them are not code changes, so they never mark a
# sha dirty (otherwise every step of `make eval` after the first would read "-dirty").
GENERATED_OUTPUTS = ("results/", "docs/RESULTS.md")


def git_sha() -> str:
    """HEAD's sha, with "-dirty" if tracked files other than generated outputs have uncommitted
    changes ("unknown" outside a git checkout)."""

    def git(*args: str) -> str:
        out = subprocess.run(
            ["git", *args], capture_output=True, text=True, cwd=repo_root(), check=False
        )
        return out.stdout if out.returncode == 0 else ""

    sha = git("rev-parse", "HEAD").strip() or "unknown"
    # Untracked files (e.g. a results file being created) are not code changes either.
    changed = [
        line[3:].strip().strip('"')
        for line in git("status", "--porcelain", "--untracked-files=no").splitlines()
        if line.strip()
    ]
    dirty = any(not p.startswith(GENERATED_OUTPUTS) for p in changed)
    return sha + ("-dirty" if dirty else "")


def utc_now() -> str:
    return dt.datetime.now(dt.UTC).isoformat(timespec="seconds")


def run_id() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")
