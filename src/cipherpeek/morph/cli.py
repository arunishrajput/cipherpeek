"""`cipherpeek mode2 sets|build`: Mode 2 anonymity sets and template books (tasks 8.3–8.5)."""

from pathlib import Path
from typing import Annotated

import typer

mode2_app = typer.Typer(help="Mode 2 design: anonymity sets and template books (ADR-007).")


@mode2_app.command("sets")
def sets_command() -> None:
    """Anonymity sets for each K of the sweep → artifacts/mode2/sets_K<k>.json +
    results/exp3_sim/sets.json (from all m0 rounds)."""
    from cipherpeek.eval.config import load_experiments_config
    from cipherpeek.eval.exp3_sim import sets_report
    from cipherpeek.morph.config import load_mode2_design

    cfg = load_experiments_config().exp3_sim
    report = sets_report(load_mode2_design(), cfg.K, cfg.selector.selector())
    for name, doc in report["by_K"].items():
        hint = doc.get("group_hint")
        extra = f"; group_hint {hint['mean_relative_padding']:.3f}" if hint else ""
        typer.echo(
            f"{name}: mean relative padding {doc['mean_relative_padding']:.3f}{extra}; "
            f"stable {doc['stable']}; sets {doc['sets']}"
        )
    typer.echo("wrote artifacts/mode2/sets_K*.json + results/exp3_sim/sets.json")


@mode2_app.command("build")
def build_command(
    points: Annotated[Path, typer.Option(help="operating points")] = Path(
        "configs/mode2_points.yaml"
    ),
) -> None:
    """Template books (all m0 rounds) for every operating point →
    artifacts/mode2/templates_<config_id>.json (what the tunnel loads in P9)."""
    import yaml

    from cipherpeek.common.paths import artifacts_dir, data_dir, resolve
    from cipherpeek.eval.config import load_experiments_config
    from cipherpeek.eval.exp3_sim import partition_for
    from cipherpeek.morph.build import build_book, load_traces, write_book
    from cipherpeek.morph.config import load_mode2_design, make_params

    design = load_mode2_design()
    selector = load_experiments_config().exp3_sim.selector.selector()
    recs, dhash = load_traces(data_dir(), selector)
    doc = yaml.safe_load(resolve(points).read_text(encoding="utf-8"))
    for name, p in doc["points"].items():
        params = make_params(
            design, K=p["K"], P=p["P"], delay_ms=p["delay_ms"], quantile=p["quantile"]
        )
        part = partition_for(recs, design, params.K)
        book = build_book(recs, part, params)
        path = write_book(book, artifacts_dir() / "mode2", selector.as_dict(), dhash)
        typer.echo(f"{name}: {path.name} ({len(book.templates)} templates, sets {part})")
