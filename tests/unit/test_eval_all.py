"""Tasks 10.1 + 10.2: the results registry claims every results/ file exactly once, the index gives
each a label and provenance, and `eval all` runs the make_eval groups in order (training missing
live models first) and writes its runtime record."""

import json
from pathlib import Path

import pytest

from cipherpeek.eval import all as eval_all
from cipherpeek.eval.registry import (
    ResultsRegistry,
    build_index,
    claim,
    load_registry,
    result_files,
)


def test_every_results_file_belongs_to_exactly_one_group() -> None:
    reg = load_registry()
    by_group = claim(reg, result_files())  # raises on unclaimed / double-claimed files
    assert sum(len(v) for v in by_group.values()) == len(result_files())


def test_index_labels_every_file_and_lists_every_figure() -> None:
    reg = load_registry()
    index = build_index(reg)
    entries = [e for g in index["groups"] for e in g["files"]]
    figures = {f for f in result_files() if f.endswith(".png")}
    assert {e["path"] for e in entries if e["type"] == "figure"} == figures
    kinds = {g["id"]: g["kind"] for g in index["groups"]}
    for g in index["groups"]:
        for e in g["files"]:
            if kinds[g["id"]] != "harness":
                assert e["label"] in reg.labels_allowed, e
    # A simulated result is never labelled LIVE (CLAUDE.md rule 2).
    by_path = {e["path"]: e["label"] for e in entries}
    assert by_path["results/exp3_sim/pareto.json"] == "SIMULATED"
    assert by_path["results/exp3/pareto_live_vs_sim.png"] == "LIVE vs SIMULATED"


def test_make_eval_groups_have_cipherpeek_commands_and_compare_policies() -> None:
    reg = load_registry()
    for g in reg.groups:
        if g.make_eval:
            assert not g.command.startswith(("python ", "./")), g.id  # offline, in-process
            assert g.compare in ("exact", "remeasured"), g.id
        else:
            assert g.compare in ("none", "remeasured"), g.id


def _registry(tmp_path: Path, groups: list[dict]) -> ResultsRegistry:
    return ResultsRegistry.model_validate(
        {
            "eval_all": {"train_env": "env-x", "runtime_file": str(tmp_path / "rt.json")},
            "labels_allowed": ["LIVE", "SIMULATED"],
            "groups": groups,
        }
    )


def _group(gid: str, files: list[str], **kw) -> dict:
    base = {
        "id": gid,
        "title": gid,
        "kind": "experiment",
        "command": f"eval {gid}",
        "make_eval": True,
        "compare": "exact",
        "files": files,
    }
    return {**base, **kw}


def test_claim_rejects_unclaimed_and_double_claimed_files(tmp_path: Path) -> None:
    reg = _registry(tmp_path, [_group("a", ["results/a/*"]), _group("b", ["results/a/x.json"])])
    with pytest.raises(ValueError, match="claimed by a, b"):
        claim(reg, ["results/a/x.json"])
    reg = _registry(tmp_path, [_group("a", ["results/a/*"])])
    with pytest.raises(ValueError, match="no group"):
        claim(reg, ["results/a/x.json", "results/b/y.png"])
    with pytest.raises(ValueError, match="no file matches"):
        claim(_registry(tmp_path, [_group("a", ["results/zz/*"])]), ["results/a/x.json"])


def test_index_takes_labels_from_files_and_figures_from_their_primary(tmp_path: Path) -> None:
    (tmp_path / "results" / "a").mkdir(parents=True)
    prov = {"experiment": "a", "label": "SIMULATED", "created_at": "t", "data_hash": "h"}
    (tmp_path / "results" / "a" / "metrics.json").write_text(json.dumps({"provenance": prov}))
    (tmp_path / "results" / "a" / "fig.png").write_bytes(b"png")
    (tmp_path / "results" / "a" / "run.json").write_text(json.dumps({"label": "pre-a"}))
    reg = _registry(
        tmp_path, [_group("a", ["results/a/metrics.json", "results/a/*"], label="LIVE")]
    )
    index = build_index(reg, tmp_path)
    (g,) = index["groups"]
    labels = {e["path"]: e["label"] for e in g["files"]}
    assert labels == {
        "results/a/metrics.json": "SIMULATED",
        "results/a/fig.png": "SIMULATED",
        "results/a/run.json": "LIVE",  # a run name is not a label: the registry's applies
    }
    assert g["provenance"]["data_hash"] == "h"
    assert g["command"] == "uv run cipherpeek eval a"


def test_eval_all_trains_missing_models_then_runs_groups_in_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    missing = iter([["m0", "m1-x"], []])
    monkeypatch.setattr(eval_all, "missing_live_models", lambda: next(missing))
    reg = _registry(
        tmp_path,
        [
            _group("one", ["results/one.json"]),
            _group("live", ["results/l.json"], make_eval=False, compare="none"),
            _group("index", ["results/index.json"], kind="harness"),
            _group("two", ["results/two.json"]),
        ],
    )
    ran: list[str] = []
    rt = eval_all.run(reg, echo=lambda _s: None, runner=ran.append)
    assert ran == [
        "train --env env-x --mode-tag m0",
        "train --env env-x --mode-tag m1-x",
        "eval one",
        "eval two",
        "eval index",  # harness steps run after the runtime record is written
    ]
    saved = json.loads((tmp_path / "rt.json").read_text())
    assert [s["command"] for s in saved["steps"]] == [f"cipherpeek {c}" for c in ran[:4]]
    assert saved["models_trained_for"] == ["m0", "m1-x"] == rt["models_trained_for"]
    assert saved["total_seconds"] >= 0


def test_eval_all_stops_when_training_does_not_reproduce_the_model_ids(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(eval_all, "missing_live_models", lambda: ["m0"])
    reg = _registry(tmp_path, [_group("one", ["results/one.json"])])
    with pytest.raises(eval_all.StepFailed, match="did not reproduce"):
        eval_all.run(reg, echo=lambda _s: None, runner=lambda _c: None)


def test_eval_all_names_the_failing_step(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(eval_all, "missing_live_models", lambda: [])

    def runner(cmd: str) -> None:
        if cmd == "eval two":
            raise RuntimeError("boom")

    reg = _registry(tmp_path, [_group("one", ["a"]), _group("two", ["b"]), _group("x", ["c"])])
    with pytest.raises(eval_all.StepFailed, match="`cipherpeek eval two` failed: boom"):
        eval_all.run(reg, echo=lambda _s: None, runner=runner)


def test_run_cli_runs_a_real_subcommand_in_process(capsys: pytest.CaptureFixture[str]) -> None:
    eval_all.run_cli("version")
    assert capsys.readouterr().out.startswith("cipherpeek ")
