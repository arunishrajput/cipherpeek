"""Clean-room reproducibility check (task 10.3) → `results/repro/clean_room.json`.

1. Clone the committed HEAD of this repo into a new directory (a clean checkout: no data/,
   artifacts/, models or sweep cache).
2. `make setup` there, then restore every dataset from its GitHub release
   (`gh release download` + `cipherpeek data unpack`, which verifies each archive's sha256).
3. `make eval` there: trains the live models, recomputes the SIMULATED sweep from scratch and
   regenerates every `make_eval` result.
4. Compare each regenerated file with the committed one:
   - JSON: sha256 of the canonical form (sorted keys, `created_at` / `git_sha` dropped); groups
     with `compare: exact` must match. `remeasured` groups (timing) are only checked for the same
     inputs (data hash, trace count, selector);
   - files the commands write outside results/ (`writes`, `configs/live.yaml`): exact bytes;
   - figures: exact bytes, reported for information (rendering is not part of the criterion).
"""

import hashlib
import json
import os
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from cipherpeek.common.paths import repo_root
from cipherpeek.common.provenance import git_sha, run_id, utc_now
from cipherpeek.eval.registry import ResultsRegistry, claim, result_files

VOLATILE_KEYS = frozenset({"created_at", "git_sha"})
INPUT_KEYS = ("data_hash", "n_traces", "data_selector")
EXTRA_EXACT = ("configs/live.yaml",)  # rewritten by `train` when the clone trains its models
OUT = "results/repro/clean_room.json"


def strip_volatile(doc: Any) -> Any:
    if isinstance(doc, dict):
        return {k: strip_volatile(v) for k, v in doc.items() if k not in VOLATILE_KEYS}
    if isinstance(doc, list):
        return [strip_volatile(v) for v in doc]
    return doc


def canonical_sha256(path: Path) -> str:
    doc = strip_volatile(json.loads(path.read_text(encoding="utf-8")))
    blob = json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _short(v: Any) -> Any:
    return v if isinstance(v, int | float | bool | None) else str(v)[:80]


def json_diff(a: Any, b: Any, path: str = "", limit: int = 20) -> list[dict[str, Any]]:
    """Differing JSON pointers (volatile keys ignored), at most `limit`."""
    out: list[dict[str, Any]] = []

    def walk(x: Any, y: Any, p: str) -> None:
        if len(out) >= limit:
            return
        if isinstance(x, dict) and isinstance(y, dict):
            for k in sorted(set(x) | set(y)):
                if k in VOLATILE_KEYS:
                    continue
                key = str(k).replace("~", "~0").replace("/", "~1")
                walk(x.get(k, "<missing>"), y.get(k, "<missing>"), f"{p}/{key}")
        elif isinstance(x, list) and isinstance(y, list) and len(x) == len(y):
            for i, (u, v) in enumerate(zip(x, y, strict=True)):
                walk(u, v, f"{p}/{i}")
        elif x != y:
            out.append({"pointer": p or "/", "committed": _short(x), "clean_room": _short(y)})

    walk(a, b, path)
    return out


def _inputs(path: Path) -> dict[str, Any]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    block = doc.get("provenance", doc) if isinstance(doc, dict) else {}
    return {k: block.get(k) for k in INPUT_KEYS}


def compare_file(rel: str, policy: str, ours: Path, theirs: Path) -> dict[str, Any]:
    row: dict[str, Any] = {"path": rel, "policy": policy}
    a, b = ours / rel, theirs / rel
    if not a.exists() or not b.exists():
        row.update(match=False, missing="committed" if not a.exists() else "clean_room")
        return row
    if rel.endswith(".json"):
        ha, hb = canonical_sha256(a), canonical_sha256(b)
        row.update(committed_sha256=ha, clean_room_sha256=hb)
        if policy == "remeasured":
            row["inputs_match"] = _inputs(a) == _inputs(b)
            row["match"] = None  # timing values are re-measured, not reproduced
        else:
            row["match"] = ha == hb
            if not row["match"]:
                row["diff"] = json_diff(
                    json.loads(a.read_text(encoding="utf-8")),
                    json.loads(b.read_text(encoding="utf-8")),
                )
    else:
        ha, hb = file_sha256(a), file_sha256(b)
        row.update(committed_sha256=ha, clean_room_sha256=hb, match=ha == hb)
    return row


def compare_trees(reg: ResultsRegistry, ours: Path, theirs: Path) -> dict[str, Any]:
    """Every make_eval file (+ what those commands write elsewhere), committed vs clean room."""
    by_group = claim(reg, result_files(ours))
    rows: list[dict[str, Any]] = []
    figures: list[dict[str, Any]] = []
    for g in reg.groups:
        if not g.make_eval:
            continue
        for rel in by_group[g.id]:
            row = compare_file(rel, g.compare, ours, theirs)
            row["group"] = g.id
            (figures if rel.endswith(".png") else rows).append(row)
        rows += [{**compare_file(w, "exact", ours, theirs), "group": g.id} for w in g.writes]
    rows += [{**compare_file(w, "exact", ours, theirs), "group": "train"} for w in EXTRA_EXACT]
    exact = [r for r in rows if r["policy"] == "exact"]
    remeasured = [r for r in rows if r["policy"] == "remeasured"]
    return {
        "files": rows,
        "figures": figures,
        "summary": {
            "exact_compared": len(exact),
            "exact_matched": sum(bool(r["match"]) for r in exact),
            "mismatched": [r["path"] for r in exact if not r["match"]],
            "remeasured": [r["path"] for r in remeasured],
            "remeasured_inputs_match": all(r.get("inputs_match") for r in remeasured),
            "figures_identical": sum(bool(r["match"]) for r in figures),
            "figures_compared": len(figures),
            "reproduced": bool(exact) and all(r["match"] for r in exact),
        },
    }


# --- orchestration -------------------------------------------------------------------------------


def _env() -> dict[str, str]:
    """The clone must use its own venv and its own repo root."""
    env = dict(os.environ)
    for k in ("VIRTUAL_ENV", "CIPHERPEEK_ROOT", "UV_PROJECT_ENVIRONMENT", "PYTHONPATH"):
        env.pop(k, None)
    return env


def _git(*args: str, cwd: Path) -> str:
    out = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)
    return out.stdout.strip()


def clean_room(
    reg: ResultsRegistry,
    releases: list[str],
    workdir: Path,
    echo: Callable[[str], None] = print,
) -> dict[str, Any]:
    root = repo_root()
    if _git("status", "--porcelain", "--untracked-files=no", cwd=root):
        raise RuntimeError("commit first: the clean room compares against the committed results")
    sha = _git("rev-parse", "HEAD", cwd=root)
    pushed = "origin/main" in _git("branch", "-r", "--contains", sha, cwd=root).split()
    repo = subprocess.run(
        ["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    run_dir = workdir / f"cleanroom-{run_id()}"
    clone = run_dir / "cipherpeek"
    log_path = run_dir / "clean_room.log"
    run_dir.mkdir(parents=True)
    t_all = time.perf_counter()
    timings: dict[str, float] = {}

    def sh(step: str, cmd: list[str], cwd: Path) -> None:
        echo(f"=== {step}: {' '.join(cmd)}")
        t0 = time.perf_counter()
        with log_path.open("a", encoding="utf-8") as log:
            log.write(f"\n=== {step}: {' '.join(cmd)} (cwd {cwd})\n")
            log.flush()
            rc = subprocess.run(cmd, cwd=cwd, env=_env(), stdout=log, stderr=subprocess.STDOUT)
        timings[step] = timings.get(step, 0.0) + round(time.perf_counter() - t0, 1)
        if rc.returncode != 0:
            raise RuntimeError(f"{step} failed ({rc.returncode}); see {log_path}")

    sh("clone", ["git", "clone", "--no-local", "--quiet", str(root), str(clone)], run_dir)
    sh("checkout", ["git", "checkout", "--quiet", "--detach", sha], clone)
    sh("make setup", ["make", "setup"], clone)
    archives_dir = clone / "data" / "archives"
    archives_dir.mkdir(parents=True)
    for tag in releases:
        sh(
            "download",
            ["gh", "release", "download", tag, "-R", repo, "-D", str(archives_dir)],
            root,
        )
    archives = sorted(archives_dir.glob("*.tar.zst"))
    for a in archives:
        sh("unpack", ["uv", "run", "cipherpeek", "data", "unpack", str(a)], clone)
    sh("make eval", ["make", "eval"], clone)

    echo("=== compare")
    cmp = compare_trees(reg, root, clone)
    runtime_path = clone / reg.eval_all.runtime_file
    runtime = json.loads(runtime_path.read_text()) if runtime_path.exists() else None
    report = {
        "provenance": {"experiment": "clean_room", "created_at": utc_now(), "git_sha": git_sha()},
        "source": {
            "git_sha": sha,
            "pushed_to_origin_main": pushed,
            "clone": "git clone --no-local",
        },
        "workdir": run_dir.name,  # the folder name only: no home path in a committed file
        "releases": releases,
        "archives": [{"file": a.name, "bytes": a.stat().st_size} for a in archives],
        "clean_room_eval": runtime,
        "timings_s": timings,
        "total_seconds": round(time.perf_counter() - t_all, 1),
        **cmp,
    }
    return report
