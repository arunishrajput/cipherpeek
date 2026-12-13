"""`cipherpeek eval exp1|exp4|latency`: regenerate results/ from stored traces."""

import typer

from cipherpeek.eval.config import load_experiments_config
from cipherpeek.models.config import load_models_config

eval_app = typer.Typer(help="Evaluation harness: experiments → results/<exp>/ (JSON + PNG).")


@eval_app.command("exp1")
def exp1_command() -> None:
    """Exp 1: closed world, Mode 0 (nested LORO; full / no-timing / early variants)."""
    from cipherpeek.eval import exp1

    report = exp1.run(load_experiments_config().exp1, load_models_config())
    for algo, variants in report["results"].items():
        for name, r in variants.items():
            m, s = r["mean"], r["std"]
            typer.echo(
                f"{algo}/{name}: top-1 {m['top1']:.4f} ± {s['top1']:.4f}, "
                f"top-3 {m['top3']:.4f} ± {s['top3']:.4f}, "
                f"macro-F1 {m['macro_f1']:.4f} ± {s['macro_f1']:.4f}"
            )
    typer.echo("wrote results/exp1/metrics.json + " + ", ".join(report["figures"]))
