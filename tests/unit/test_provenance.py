"""`git_sha()` marks a sha dirty for code/config changes, never for regenerated outputs (results/,
docs/RESULTS.md): `make eval` rewrites tracked result files as it goes."""

import subprocess
from pathlib import Path

import pytest

from cipherpeek.common.provenance import git_sha


def _git(root: Path, *args: str) -> str:
    out = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True)
    return out.stdout.strip()


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.email", "t@example.invalid")
    _git(tmp_path, "config", "user.name", "t")
    (tmp_path / "results").mkdir()
    (tmp_path / "docs").mkdir()
    for f in ("code.py", "results/m.json", "docs/RESULTS.md", "docs/OTHER.md"):
        (tmp_path / f).write_text("v1\n")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "init")
    monkeypatch.setenv("CIPHERPEEK_ROOT", str(tmp_path))
    return tmp_path


def test_clean_tree(repo: Path) -> None:
    assert git_sha() == _git(repo, "rev-parse", "HEAD")


def test_regenerated_outputs_and_untracked_files_are_not_dirty(repo: Path) -> None:
    (repo / "results" / "m.json").write_text("v2\n")
    (repo / "docs" / "RESULTS.md").write_text("v2\n")
    (repo / "results" / "new.json").write_text("new\n")
    assert not git_sha().endswith("-dirty")


@pytest.mark.parametrize("path", ["code.py", "docs/OTHER.md"])
def test_code_and_doc_changes_are_dirty(repo: Path, path: str) -> None:
    (repo / path).write_text("v2\n")
    assert git_sha() == _git(repo, "rev-parse", "HEAD") + "-dirty"
