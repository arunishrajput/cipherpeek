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


@eval_app.command("exp4")
def exp4_command() -> None:
    """Exp 4: open world, Mode 0 (site-disjoint nested CV; PR curve, AUPRC, FPR @ TPR)."""
    from cipherpeek.eval import exp4

    report = exp4.run(load_experiments_config().exp4, load_models_config())
    for algo, variants in report["results"].items():
        for name, r in variants.items():
            p, m, s = r["pooled"], r["mean"], r["std"]
            f = p["fpr_at_tpr"]
            at = f"{f['fpr']:.4f}" if f["reached"] else f"not reached (max TPR {f['max_tpr']:.4f})"
            typer.echo(
                f"{algo}/{name}: pooled AUPRC {p['auprc']:.4f}, FPR@TPR{f['target_tpr']:g} {at}; "
                f"at the inner threshold: TPR {m['tpr']:.4f} ± {s['tpr']:.4f}, "
                f"FPR {m['fpr']:.4f} ± {s['fpr']:.4f}, precision {m['precision']:.4f}"
            )
    typer.echo("wrote results/exp4/metrics.json + " + ", ".join(report["figures"]))


@eval_app.command("latency")
def latency_command() -> None:
    """Feature extraction + predict per trace, warm, for the models in configs/live.yaml."""
    from cipherpeek.eval import latency

    report = latency.run(load_experiments_config().latency, load_models_config())
    for r in report["models"]:
        t = r["total_ms"]
        typer.echo(
            f"{r['algo']}/{r['stage']}: p50 {t['p50']:.2f} ms, p95 {t['p95']:.2f} ms, "
            f"max {t['max']:.2f} ms over {r['n_traces']} traces"
        )
    typer.echo(f"wrote {report['file']}")
