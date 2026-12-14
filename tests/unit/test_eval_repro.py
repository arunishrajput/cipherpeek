"""Task 10.3: the clean-room comparison. JSON results match when only created_at / git_sha
differ; any other change is a mismatch with the differing pointers listed; timing results are
re-measured (only their inputs must match); generated configs compare byte for byte; figures
are reported for information only."""

import json
from pathlib import Path

from cipherpeek.eval.registry import ResultsRegistry
from cipherpeek.eval.repro import canonical_sha256, compare_trees, json_diff, strip_volatile


def _write(root: Path, rel: str, obj: object) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(obj, bytes):
        p.write_bytes(obj)
    else:
        p.write_text(obj if isinstance(obj, str) else json.dumps(obj))


def _doc(top1: float, when: str, sha: str, n: int = 10) -> dict:
    prov = {"label": "LIVE", "created_at": when, "git_sha": sha, "data_hash": "h", "n_traces": n}
    return {"provenance": prov, "results": {"top1": top1}}


def _reg() -> ResultsRegistry:
    base = {"kind": "experiment", "make_eval": True, "title": "t"}
    return ResultsRegistry.model_validate(
        {
            "eval_all": {"train_env": "e", "runtime_file": "results/repro/rt.json"},
            "labels_allowed": ["LIVE"],
            "groups": [
                {
                    **base,
                    "id": "exp",
                    "command": "eval exp",
                    "compare": "exact",
                    "files": ["results/exp/*"],
                    "writes": ["configs/points.yaml"],
                },
                {
                    **base,
                    "id": "lat",
                    "command": "eval lat",
                    "compare": "remeasured",
                    "files": ["results/lat.json"],
                },
                {
                    **base,
                    "id": "probe",
                    "command": "x",
                    "make_eval": False,
                    "compare": "none",
                    "files": ["results/probe.json"],
                },
            ],
        }
    )


def _tree(root: Path, top1: float, when: str, lat_ms: float, n: int = 10) -> None:
    _write(root, "results/exp/metrics.json", _doc(top1, when, f"sha-{when}"))
    _write(root, "results/exp/fig.png", b"png-" + when.encode())
    _write(
        root, "results/lat.json", {"provenance": {"data_hash": "h", "n_traces": n}, "p50": lat_ms}
    )
    _write(root, "results/probe.json", {"label": "LIVE", "created_at": when})
    _write(root, "configs/points.yaml", "a: 1\n")
    _write(root, "configs/live.yaml", "models: []\n")


def test_canonical_hash_ignores_only_timestamps_and_shas(tmp_path: Path) -> None:
    _write(tmp_path, "a.json", _doc(0.5, "t1", "s1"))
    _write(tmp_path, "b.json", _doc(0.5, "t2", "s2-dirty"))
    _write(tmp_path, "c.json", _doc(0.5001, "t1", "s1"))
    assert canonical_sha256(tmp_path / "a.json") == canonical_sha256(tmp_path / "b.json")
    assert canonical_sha256(tmp_path / "a.json") != canonical_sha256(tmp_path / "c.json")
    assert strip_volatile({"x": [{"created_at": 1, "y": 2}]}) == {"x": [{"y": 2}]}


def test_reproduced_when_only_volatile_fields_and_timings_differ(tmp_path: Path) -> None:
    ours, theirs = tmp_path / "a", tmp_path / "b"
    _tree(ours, 0.5, "t1", 10.0)
    _tree(theirs, 0.5, "t2", 12.5)
    s = compare_trees(_reg(), ours, theirs)["summary"]
    # metrics.json + points.yaml + live.yaml; the probe (not make_eval) is never compared
    assert s["exact_compared"] == 3 == s["exact_matched"]
    assert s["reproduced"] is True
    assert s["remeasured"] == ["results/lat.json"] and s["remeasured_inputs_match"] is True
    assert (s["figures_identical"], s["figures_compared"]) == (0, 1)  # informational only


def test_a_changed_number_is_a_mismatch_with_its_pointer(tmp_path: Path) -> None:
    ours, theirs = tmp_path / "a", tmp_path / "b"
    _tree(ours, 0.5, "t1", 10.0)
    _tree(theirs, 0.75, "t1", 10.0, n=11)
    out = compare_trees(_reg(), ours, theirs)
    s = out["summary"]
    assert s["reproduced"] is False and s["mismatched"] == ["results/exp/metrics.json"]
    assert s["remeasured_inputs_match"] is False  # a different trace count is a different input
    (row,) = [r for r in out["files"] if r["path"] == "results/exp/metrics.json"]
    assert row["diff"] == [{"pointer": "/results/top1", "committed": 0.5, "clean_room": 0.75}]


def test_missing_or_changed_generated_config_is_a_mismatch(tmp_path: Path) -> None:
    ours, theirs = tmp_path / "a", tmp_path / "b"
    _tree(ours, 0.5, "t1", 10.0)
    _tree(theirs, 0.5, "t1", 10.0)
    (theirs / "configs" / "points.yaml").write_text("a: 2\n")
    (theirs / "configs" / "live.yaml").unlink()
    s = compare_trees(_reg(), ours, theirs)["summary"]
    assert s["mismatched"] == ["configs/points.yaml", "configs/live.yaml"]


def test_json_diff_lists_added_and_changed_keys() -> None:
    d = json_diff({"a": 1, "b": {"c": 2}, "created_at": "x"}, {"a": 1, "b": {"c": 3, "d": 4}})
    assert d == [
        {"pointer": "/b/c", "committed": 2, "clean_room": 3},
        {"pointer": "/b/d", "committed": "<missing>", "clean_room": 4},
    ]
