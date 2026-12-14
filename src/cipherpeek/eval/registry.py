"""The results registry (`configs/results.yaml`) and `results/index.json` (task 10.2).

Every JSON and PNG under `results/` belongs to exactly one group: the command that writes it.
The index lists each file with its label (LIVE / SIMULATED / REPLAY), the provenance block of
the group's primary JSON, the command that regenerates it, and whether `make eval` does. The
dashboard's results view reads the index (FR-UI6). No value in the index is computed here: it
only points at files and copies their provenance (CLAUDE.md rule 2).
"""

import fnmatch
import json
from pathlib import Path
from typing import Any, Literal

from cipherpeek.common.config import StrictModel, load_yaml
from cipherpeek.common.paths import repo_root
from cipherpeek.common.provenance import git_sha, utc_now

INDEXED_SUFFIXES = (".json", ".png")
INDEX_PATH = "results/index.json"
PROVENANCE_KEYS = (
    "experiment",
    "label",
    "created_at",
    "git_sha",
    "data_selector",
    "data_hash",
    "n_traces",
)

Kind = Literal["experiment", "dataset", "harness", "live-check", "environment"]
Compare = Literal["exact", "remeasured", "none"]


class Group(StrictModel):
    id: str
    title: str
    kind: Kind
    command: str
    make_eval: bool
    compare: Compare
    files: tuple[str, ...]
    label: str | None = None
    labels: dict[str, str] = {}
    writes: tuple[str, ...] = ()
    optional: bool = False

    def run_line(self) -> str:
        """The command as a user types it."""
        if self.command.startswith("python "):
            return f"uv run {self.command}"
        if self.command.startswith("./"):
            return self.command
        return f"uv run cipherpeek {self.command}"


class EvalAll(StrictModel):
    train_env: str
    runtime_file: str
    then: tuple[str, ...] = ()  # commands run after the index (the write-up)


class CleanRoom(StrictModel):
    releases: tuple[str, ...]


class ResultsRegistry(StrictModel):
    eval_all: EvalAll
    clean_room: CleanRoom = CleanRoom(releases=())
    labels_allowed: tuple[str, ...]
    groups: tuple[Group, ...]

    def group(self, group_id: str) -> Group:
        for g in self.groups:
            if g.id == group_id:
                return g
        raise KeyError(group_id)


def load_registry(path: Path | None = None) -> ResultsRegistry:
    reg = ResultsRegistry.model_validate(load_yaml(path or "results"))
    ids = [g.id for g in reg.groups]
    if len(ids) != len(set(ids)):
        raise ValueError("configs/results.yaml: duplicate group ids")
    return reg


def result_files(root: Path | None = None) -> list[str]:
    """Every JSON/PNG under results/, repo-relative (posix), sorted; hidden files skipped."""
    root = root or repo_root()
    base = root / "results"
    out = []
    for p in base.rglob("*"):
        rel = p.relative_to(root)
        hidden = any(part.startswith(".") for part in rel.parts)
        if p.is_file() and p.suffix in INDEXED_SUFFIXES and not hidden:
            out.append(rel.as_posix())
    return sorted(out)


def _matches(group: Group, files: list[str]) -> list[str]:
    """The group's files in its listed order (first match of each glob), without repeats."""
    seen: list[str] = []
    for pattern in group.files:
        for f in files:
            if fnmatch.fnmatchcase(f, pattern) and f not in seen:
                seen.append(f)
    return seen


def claim(reg: ResultsRegistry, files: list[str]) -> dict[str, list[str]]:
    """group id -> its files. Every file must belong to exactly one group, and every
    non-optional group must match at least one file."""
    by_group = {g.id: _matches(g, files) for g in reg.groups}
    owners: dict[str, list[str]] = {}
    for gid, fs in by_group.items():
        for f in fs:
            owners.setdefault(f, []).append(gid)
    problems = [f"{f}: claimed by {', '.join(g)}" for f, g in owners.items() if len(g) > 1]
    problems += [f"{f}: no group in configs/results.yaml" for f in files if f not in owners]
    problems += [
        f"group {g.id}: no file matches {list(g.files)}"
        for g in reg.groups
        if not by_group[g.id] and not g.optional
    ]
    if problems:
        raise ValueError("results registry:\n  " + "\n  ".join(problems))
    return by_group


def read_provenance(path: Path) -> dict[str, Any]:
    """Experiments nest it under `provenance`; dataset reports and checks keep it at the top."""
    doc = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(doc, dict):
        return {}
    block = doc.get("provenance") if isinstance(doc.get("provenance"), dict) else doc
    return {k: block[k] for k in PROVENANCE_KEYS if block.get(k) is not None}


def file_label(
    reg: ResultsRegistry, group: Group, path: str, prov: dict[str, Any], primary: str | None
) -> str | None:
    """A per-file override, else the file's own label, else (figures) the primary JSON's label,
    else the group's. A JSON whose `label` is a run name (not LIVE/...) takes the group's."""
    if path in group.labels:
        label: str | None = group.labels[path]
    elif prov.get("label") in reg.labels_allowed:
        label = prov["label"]
    elif path.endswith(".png") and primary is not None:
        label = primary
    else:
        label = group.label if group.label is not None else primary
    if label is None and group.kind != "harness":
        raise ValueError(f"{path}: no label (LIVE / SIMULATED / REPLAY) in the file or registry")
    if label is not None and label not in reg.labels_allowed:
        raise ValueError(f"{path}: label {label!r} not in {list(reg.labels_allowed)}")
    return label


def build_index(reg: ResultsRegistry, root: Path | None = None) -> dict[str, Any]:
    root = root or repo_root()
    files = [f for f in result_files(root) if f != INDEX_PATH]
    by_group = claim(reg, files)
    groups = []
    for g in reg.groups:
        fs = by_group[g.id]
        if not fs:
            continue
        primary = next((f for f in fs if f.endswith(".json")), None)
        prov = read_provenance(root / primary) if primary else {}
        primary_label = file_label(reg, g, primary, prov, None) if primary else g.label
        entries = []
        for f in fs:
            own = read_provenance(root / f) if f.endswith(".json") else {}
            entries.append(
                {
                    "path": f,
                    "type": "figure" if f.endswith(".png") else "json",
                    "label": file_label(reg, g, f, own, primary_label),
                }
            )
        groups.append(
            {
                "id": g.id,
                "title": g.title,
                "kind": g.kind,
                "command": g.run_line(),
                "make_eval": g.make_eval,
                "compare": g.compare,
                "label": primary_label,
                "primary": primary,
                "provenance": prov,
                "files": entries,
            }
        )
    all_entries = [e for g in groups for e in g["files"]]
    return {
        "provenance": {
            "experiment": "results-index",
            "created_at": utc_now(),
            "git_sha": git_sha(),
            "registry": "configs/results.yaml",
        },
        "labels_allowed": list(reg.labels_allowed),
        "counts": {
            "groups": len(groups),
            "files": len(all_entries),
            "figures": sum(e["type"] == "figure" for e in all_entries),
            "regenerated_by_make_eval": sum(len(g["files"]) for g in groups if g["make_eval"]),
        },
        "groups": groups,
    }
