"""`cipherpeek calibrate fit|apply` (task 11.4; `make calibrate ENV=<env>` collects first)."""

from typing import Annotated

import typer

calibrate_app = typer.Typer(help="Network calibration: evaluate on a held-out round, apply.")

NEXT = (
    "Then rebuild the observer image with the new mapping: `make up` (needs internet). "
    "Revert: `git checkout configs/live.yaml && make up`."
)


@calibrate_app.callback(no_args_is_help=True)
def main() -> None:
    """Network calibration (collect with `make calibrate ENV=<env>` first)."""


@calibrate_app.command("fit")
def fit_command(
    env: Annotated[str, typer.Option(help="the new network's environment tag (as collected)")],
) -> None:
    """Score home / timing-free / home+new models on the new network's held-out round ->
    results/calibration/<env>.json. Changes no live model."""
    from cipherpeek.calibration.config import load_calibration_config
    from cipherpeek.calibration.core import fit
    from cipherpeek.common.paths import data_dir, results_dir
    from cipherpeek.common.provenance import write_json
    from cipherpeek.models.config import load_models_config

    cfg = load_calibration_config()
    if env == cfg.home_env:
        raise typer.BadParameter("the calibrated env must differ from the home env")
    doc = fit(env, cfg, load_models_config(), data_dir(), log=typer.echo)
    out = results_dir() / "calibration" / f"{env}.json"
    write_json(out, doc)
    col = doc["collection"]["total"]
    rec = doc["recommendation"]
    typer.echo(
        f"\ncollection: {col['attempts']} attempts, {col['wall_min']:.1f} min, "
        f"{col['mb_through_tunnel']:.0f} MB through the tunnel · fit {doc['fit_s']:.0f} s"
    )
    pooled = ", ".join(f"{k} {v:.3f}" for k, v in rec["pooled_correct"].items() if v is not None)
    typer.echo(f"correct final verdicts on the held-out round: {pooled or '—'}")
    typer.echo(f"wrote {out}")
    if rec["variant"] == "calibrated":
        typer.echo(f"Recommended: `uv run cipherpeek calibrate apply --env {env}`. {NEXT}")
    elif rec["variant"] == "home_no_timing":
        typer.echo(f"Recommended: `uv run cipherpeek calibrate apply --no-timing`. {NEXT}")
    elif rec["variant"] == "home":
        typer.echo("Recommended: keep the home models (nothing to apply).")


@calibrate_app.command("apply")
def apply_command(
    env: Annotated[
        str | None, typer.Option(help="new network's env: train on home + all its rounds")
    ] = None,
    no_timing: Annotated[
        bool, typer.Option("--no-timing", help="home data, no timing features (no new data)")
    ] = False,
) -> None:
    """Register the chosen variant's final + early models for every demo mode and point
    configs/live.yaml at them."""
    from cipherpeek.calibration.config import load_calibration_config
    from cipherpeek.calibration.core import apply
    from cipherpeek.models.config import load_models_config

    if (env is None) == (not no_timing):
        raise typer.BadParameter("give exactly one of --env <env> or --no-timing")
    cfg = load_calibration_config()
    entries = apply(
        "no-timing" if no_timing else "calibrated",
        cfg,
        load_models_config(),
        target=env,
        log=typer.echo,
    )
    if not entries:
        raise typer.Exit("nothing applied: no mode had the data it needs")
    typer.echo(f"configs/live.yaml: {len(entries)} entries replaced. {NEXT}")
