"""`cipherpeek eval exp1|exp2|exp3|exp4|latency|parity|live-e2e|baselines|sim-validity|exp3-sim|
size-hist|all|index`: regenerate results/ (live-e2e browses; `all` is `make eval`)."""

import logging
from pathlib import Path
from typing import Annotated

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


@eval_app.command("exp2")
def exp2_command() -> None:
    """Exp 2: Mode 1 vs the baseline (zero-shot) and a retrained (defense-aware) attacker."""
    from cipherpeek.eval import exp2

    report = exp2.run(load_experiments_config().exp2, load_models_config())
    for algo, r in report["results"].items():
        parts = []
        for key in ("m0_loro", "zero_shot", "aware"):
            m, s = r[key]["mean"], r[key]["std"]
            parts.append(f"{key} top-1 {m['top1']:.4f} ± {s['top1']:.4f}")
        typer.echo(
            f"{algo}: "
            + "; ".join(parts)
            + f"; drop {r['drop_top1']:.4f}, rebound {r['rebound_top1']:.4f}"
        )
    o = report["overhead_summary"]
    typer.echo(
        "overhead (mean over sites): BO total "
        + ", ".join(
            f"{k} {o[k]['mean_over_sites']:.4f}"
            for k in ("bo_total", "bo_up", "bo_down", "to_page_load", "to_wire")
            if o[k]["mean_over_sites"] is not None
        )
    )
    typer.echo(
        "wrote results/exp2/metrics.json + " + ", ".join(report["figures"] + report["files"])
    )


@eval_app.command("size-hist")
def size_hist_command() -> None:
    """Task 7.6: Mode 1 packet lengths vs the bucket sizes, from the stored traces."""
    from cipherpeek.eval import sizes

    report = sizes.run(load_experiments_config().size_hist)
    for d, by in report["directions"].items():
        m1 = by["m1"]
        typer.echo(
            f"{d}: Mode 1 packets on a bucket {m1['on_bucket']}/{m1['packets']} "
            f"({m1['on_bucket_share']:.4f}); m0 {by['m0']['on_bucket']}/{by['m0']['packets']}"
        )
    typer.echo("wrote results/phase7/mode1_size_hist.json + " + ", ".join(report["figures"]))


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


@eval_app.command("parity")
def parity_command() -> None:
    """Task 5.6: the live m0 models on headed demo-browser visits vs the headless control."""
    from cipherpeek.eval import parity

    report = parity.run(load_experiments_config().parity)
    for key, groups in report["results"].items():
        typer.echo(
            f"{key}: "
            + "; ".join(
                f"{g} correct {r['correct']}/{r['n']} (unknown {r['unknown']}, wrong "
                f"{r['wrong_site']}, top-1 {r['top1_match']}/{r['n']})"
                for g, r in groups.items()
            )
        )
    f = report["flag_rule"]
    typer.echo(
        f"flag rule ({f['primary']}): headless - headed = {f['drop']}, flag_drop "
        f"{f['flag_drop']} -> flagged {f['flagged']}"
    )
    typer.echo(f"wrote {report['file']}")


@eval_app.command("live-e2e")
def live_e2e_command(
    env: Annotated[str, typer.Option("--env", help="network environment tag, e.g. home-wifi")],
) -> None:
    """Task 5.7: every monitored site once through the headed demo launcher, live (needs make up
    + internet); writes results/phase5/live_e2e_<tag>.json + results/perf/live_latency.json."""
    from cipherpeek.collector.config import load_collector_config, load_sites
    from cipherpeek.common.logs import setup_logging
    from cipherpeek.eval import live_e2e

    setup_logging(None)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    report = live_e2e.run(
        load_experiments_config().live_e2e, load_collector_config(), load_sites(), env
    )
    for stage, c in report["summary"].items():
        typer.echo(
            f"{stage}: correct {c['correct']}/{c['n']}, wrong {c['wrong_site']}, unknown "
            f"{c['unknown']}, missing {c['missing']}, in top-3 {c['in_top3']}/{c['n']}"
        )
    lat = report["latency"]
    for stage, st in lat["stages"].items():
        if st:
            typer.echo(
                f"latency {stage}: p50 {st['p50']:.1f} ms, p95 {st['p95']:.1f} ms, max "
                f"{st['max']:.1f} ms (n={st['n']}; target < {lat['target_ms']:g} ms)"
            )
    typer.echo(f"wrote {report['file']} + {report['latency_file']}")


@eval_app.command("baselines")
def baselines_command() -> None:
    """Median m0 page-load time per site (the dashboard's live TO reference)."""
    from cipherpeek.eval import baselines

    report = baselines.run(load_experiments_config().baselines.page_load)
    sites = report["sites"]
    typer.echo(
        f"wrote results/{'/'.join(baselines.OUT)}: {len(sites)} sites, "
        f"{report['provenance']['n_traces']} traces"
    )


@eval_app.command("exp3")
def exp3_command() -> None:
    """Task 9.6: Exp 3 LIVE at the chosen Mode 2 operating points (+ the interleaved TO) →
    results/exp3/."""
    from cipherpeek.eval import exp3

    report = exp3.run(load_experiments_config().exp3, load_models_config())
    for name, r in report["points"].items():
        p, ov = r["privacy"], r["overhead_vs_m0"]["summary"]["bo_total"]["mean_over_sites"]
        typer.echo(
            f"{name} [{r['label']}, {r['strongest']}]: top-1 {p['top1']:.4f}, set-level "
            f"{p['set_level']:.4f}, within-set {p['within_set']:.4f} "
            f"vs {r['chance_within_set']:.4f}, BO {ov:.3f}"
        )
    for name, why in report["missing"].items():
        typer.echo(f"{name}: not collected yet ({why})")
    outputs = ", ".join(report["figures"] + report["files"])
    typer.echo(f"wrote results/exp3/metrics.json + {outputs}")


@eval_app.command("sim-validity")
def sim_validity_command() -> None:
    """Task 8.8: Mode 1 SIMULATED on the m0 traces vs LIVE Mode 1 → results/exp3_sim/."""
    from cipherpeek.eval.exp3_sim import sim_validity

    report = sim_validity(load_experiments_config().sim_validity, load_models_config())
    for algo, r in report["attack"].items():
        a, z = r["aware_loro"], r["zero_shot"]
        typer.echo(
            f"{algo}: aware top-1 sim {a['sim']['mean']['top1']:.4f} vs live "
            f"{a['live']['mean']['top1']:.4f}; zero-shot sim {z['sim']['mean']['top1']:.4f} vs "
            f"live {z['live']['mean']['top1']:.4f}; trained on sim, tested on live "
            f"{r['train_sim_test_live']['pooled']['top1']:.4f}"
        )
    t = report["traffic"]
    typer.echo(
        f"BO total (mean over sites): sim {t['sim_vs_m0']['mean_over_sites']['bytes_total']:.4f}"
        f" vs live {t['live_vs_m0']['mean_over_sites']['bytes_total']:.4f}"
    )
    typer.echo("wrote results/exp3_sim/sim_validity.json")


@eval_app.command("all")
def all_command() -> None:
    """Task 10.1 (`make eval`): every offline result from the stored traces, in the order of
    configs/results.yaml; trains missing live models first; logs each step's runtime."""
    from cipherpeek.eval import all as eval_all
    from cipherpeek.eval.registry import load_registry

    try:
        eval_all.run(load_registry(), echo=typer.echo)
    except eval_all.StepFailed as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc


@eval_app.command("index")
def index_command() -> None:
    """Task 10.2: results/index.json — every results/ file with its label, provenance and the
    command that regenerates it (configs/results.yaml)."""
    from cipherpeek.common.paths import resolve
    from cipherpeek.common.provenance import write_json
    from cipherpeek.eval.registry import INDEX_PATH, build_index, load_registry

    index = build_index(load_registry())
    write_json(resolve(INDEX_PATH), index)
    c = index["counts"]
    typer.echo(
        f"wrote {INDEX_PATH}: {c['groups']} groups, {c['files']} files ({c['figures']} figures), "
        f"{c['regenerated_by_make_eval']} regenerated by make eval"
    )


def report_command() -> None:
    """Task 10.4: docs/RESULTS.md from the results JSON (registered as `cipherpeek report`)."""
    from cipherpeek.eval import report

    out = report.write()
    typer.echo(f"wrote {out.relative_to(out.parents[1])}")


@eval_app.command("clean-room")
def clean_room_command(
    workdir: Annotated[
        Path | None, typer.Option(help="where the clone goes (default: the system temp dir)")
    ] = None,
) -> None:
    """Task 10.3: clone the committed HEAD, restore every dataset from its release, run
    `make setup eval` there and compare the results → results/repro/clean_room.json (~1 h: the
    SIMULATED sweep is recomputed from scratch)."""
    import tempfile

    from cipherpeek.common.paths import resolve
    from cipherpeek.common.provenance import write_json
    from cipherpeek.eval import repro
    from cipherpeek.eval.registry import load_registry

    reg = load_registry()
    base = workdir or Path(tempfile.gettempdir())
    report = repro.clean_room(reg, list(reg.clean_room.releases), base.resolve(), echo=typer.echo)
    write_json(resolve(repro.OUT), report)
    s = report["summary"]
    typer.echo(
        f"exact: {s['exact_matched']}/{s['exact_compared']} reproduced; mismatched "
        f"{s['mismatched'] or 'none'}; re-measured {s['remeasured']} (same inputs: "
        f"{s['remeasured_inputs_match']}); figures identical {s['figures_identical']}/"
        f"{s['figures_compared']} (informational)"
    )
    typer.echo(f"clone kept in {base.resolve() / report['workdir']} (delete it when done)")
    typer.echo(f"wrote {repro.OUT}")
    if not s["reproduced"]:
        raise typer.Exit(1)


@eval_app.command("exp3-sim")
def exp3_sim_command(
    fresh: Annotated[bool, typer.Option(help="recompute cached points")] = False,
    only: Annotated[list[str] | None, typer.Option(help="run only these points")] = None,
) -> None:
    """Task 8.9: the SIMULATED Mode 2 sweep → results/exp3_sim/pareto.{json,png} and
    configs/mode2_points.yaml. Resumable: finished points are cached in artifacts/exp3_sim/."""
    from cipherpeek.eval.exp3_sim import sweep
    from cipherpeek.morph.config import load_mode2_design

    report = sweep(
        load_experiments_config().exp3_sim,
        load_mode2_design(),
        load_models_config(),
        fresh=fresh,
        only=only,
        log=typer.echo,
    )
    if only:
        return
    typer.echo(f"front: {report['front']}")
    typer.echo(f"operating points: {report['operating_points']}")
    typer.echo("wrote results/exp3_sim/pareto.json + pareto.png, configs/mode2_points.yaml")
