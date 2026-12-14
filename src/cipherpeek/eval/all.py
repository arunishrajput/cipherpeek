"""`cipherpeek eval all` (= `make eval`, task 10.1): every offline result, in one command.

Runs the `make_eval` groups of `configs/results.yaml` in their listed order, each exactly as a
user would type it (in-process, through the same CLI), from the stored traces. Before that it
trains any model `configs/live.yaml` names but `artifacts/models/` lacks (a fresh clone has
none; training is deterministic, so the ids come out the same, which is checked). Each step's
wall time and the total are printed and written to `results/repro/eval_runtime.json`; then the
results index is rebuilt. Fails fast: the first failing step stops the run.
"""

import shlex
import time
from collections.abc import Callable
from typing import Any

from cipherpeek.common.paths import artifacts_dir, resolve
from cipherpeek.common.provenance import git_sha, utc_now, write_json
from cipherpeek.eval.registry import ResultsRegistry


class StepFailed(RuntimeError):
    pass


def run_cli(command: str) -> None:
    """Run one `cipherpeek` sub-command in-process, as typed on the command line."""
    import typer

    from cipherpeek.cli import app

    cmd = typer.main.get_command(app)
    rc = cmd.main(args=shlex.split(command), prog_name="cipherpeek", standalone_mode=False)
    if isinstance(rc, int) and rc != 0:
        raise StepFailed(f"`cipherpeek {command}` exited with {rc}")


def missing_live_models() -> list[str]:
    """Mode tags whose configs/live.yaml models are not in artifacts/models (in file order)."""
    from cipherpeek.models import registry

    tags: list[str] = []
    for e in registry.load_live_config().models:
        for model_id in (e.final, e.early):
            have = (registry.registry_dir() / model_id / registry.META_FILE).exists()
            if not have and e.mode_tag not in tags:
                tags.append(e.mode_tag)
    return tags


def _sweep_cache_files() -> int:
    d = artifacts_dir() / "exp3_sim"
    return sum(1 for p in d.glob("*.json")) if d.is_dir() else 0


def run(
    reg: ResultsRegistry,
    echo: Callable[[str], None] = print,
    runner: Callable[[str], None] = run_cli,
) -> dict[str, Any]:
    from cipherpeek.eval.latency import machine

    t_all = time.perf_counter()
    steps: list[dict[str, Any]] = []

    def step(command: str, why: str) -> None:
        echo(f"\n=== cipherpeek {command}  ({why})")
        t0 = time.perf_counter()
        try:
            runner(command)
        except Exception as exc:  # noqa: BLE001 - report which step failed, then stop
            raise StepFailed(f"step `cipherpeek {command}` failed: {exc}") from exc
        secs = time.perf_counter() - t0
        steps.append({"command": f"cipherpeek {command}", "why": why, "seconds": round(secs, 1)})
        echo(f"=== done in {secs:.1f} s")

    tags = missing_live_models()
    for tag in tags:
        step(f"train --env {reg.eval_all.train_env} --mode-tag {tag}", "models for live.yaml")
    still = missing_live_models()
    if still:
        raise StepFailed(
            f"after training, configs/live.yaml still names missing models for {still}: "
            "training did not reproduce the registered model ids"
        )

    cache_before = _sweep_cache_files()
    for g in reg.groups:
        if g.make_eval and g.kind != "harness":
            step(g.command, g.id)
    cache_after = _sweep_cache_files()

    total = time.perf_counter() - t_all
    runtime = {
        "provenance": {
            "experiment": "eval_all",
            "created_at": utc_now(),
            "git_sha": git_sha(),
        },
        "machine": machine(),
        "models_trained_for": tags,
        "exp3_sim_cache_files": {"before": cache_before, "after": cache_after},
        "steps": steps,
        "total_seconds": round(total, 1),
    }
    write_json(resolve(reg.eval_all.runtime_file), runtime)
    echo(f"\nmake eval: {len(steps)} steps in {total / 60:.1f} min → {reg.eval_all.runtime_file}")

    for g in reg.groups:
        if g.make_eval and g.kind == "harness":
            step(g.command, g.id)
    for command in reg.eval_all.then:
        step(command, "write-up")
    return runtime
