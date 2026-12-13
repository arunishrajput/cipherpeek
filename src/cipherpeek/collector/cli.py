"""`cipherpeek collect …` (probe, run, leakcheck) and `cipherpeek data …` (report, pack, unpack)."""

import logging
from pathlib import Path
from typing import Annotated

import typer

from cipherpeek.common.logs import setup_logging
from cipherpeek.common.paths import data_dir, repo_root

collect_app = typer.Typer(help="Automated clean-profile browsing through the tunnel.")
data_app = typer.Typer(help="Dataset report, packing and restore.")

EnvOpt = Annotated[str, typer.Option("--env", help="network environment tag, e.g. home-wifi")]
ConfigOpt = Annotated[
    Path | None, typer.Option("--config", help="collector YAML (default: configs/collector.yaml)")
]
SitesOpt = Annotated[
    Path | None, typer.Option("--sites", help="sites YAML (default: configs/sites.yaml)")
]
LogOpt = Annotated[str | None, typer.Option("--log-level", help="DEBUG, INFO, WARNING…")]


@collect_app.callback(no_args_is_help=True)
def collect_main() -> None:
    """Collector: probe candidate sites, collect rounds, verify nothing leaks."""


def _logging(level: str | None) -> None:
    setup_logging(level)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per API poll otherwise


def _ids(value: str | None) -> list[str] | None:
    return [x.strip() for x in value.split(",") if x.strip()] if value else None


@collect_app.command("probe")
def probe_cmd(
    env: EnvOpt,
    only: Annotated[str | None, typer.Option(help="comma-separated site ids (default all)")] = None,
    spares: Annotated[bool, typer.Option(help="also probe the spares")] = True,
    out: Annotated[Path | None, typer.Option(help="results JSON path")] = None,
    config: ConfigOpt = None,
    sites: SitesOpt = None,
    log_level: LogOpt = None,
) -> None:
    """Load each candidate site a few times; write results/phase3/site_probe.json."""
    from cipherpeek.collector.config import load_collector_config, load_sites
    from cipherpeek.collector.probe import run_probe
    from cipherpeek.collector.run import open_session

    _logging(log_level)
    cfg, sc = load_collector_config(config), load_sites(sites)
    candidates = [*sc.sites, *(sc.spares if spares else ())]
    wanted = _ids(only)
    if wanted:
        candidates = [sc.get(i) for i in wanted]
    out = out or repo_root() / "results" / "phase3" / "site_probe.json"
    with open_session(cfg, sc, data_dir()) as s:
        res = run_probe(s, env, candidates, {x.id for x in sc.spares}, out)
    t = res["totals"]
    typer.echo(
        f"wrote {out}: {t['ok']}/{t['attempts']} visits ok; replace: "
        + ", ".join(x["site_id"] for x in res["sites"] if x["recommendation"] == "replace")
    )


@collect_app.command("run")
def run_cmd(
    env: EnvOpt,
    mode_tag: Annotated[str, typer.Option("--mode-tag", help="dataset tag (m0)")] = "m0",
    rounds: Annotated[int, typer.Option(help="number of rounds")] = 5,
    first_round: Annotated[int, typer.Option(help="first round number (append later)")] = 1,
    visits: Annotated[int, typer.Option(help="visits per monitored site per round")] = 6,
    unmonitored_visits: Annotated[
        int, typer.Option(help="visits per unmonitored site per round")
    ] = 2,
    only: Annotated[str | None, typer.Option(help="comma-separated site ids (pilot)")] = None,
    retry_exhausted: Annotated[
        bool, typer.Option(help="give slots that used all their attempts a fresh budget")
    ] = False,
    config: ConfigOpt = None,
    sites: SitesOpt = None,
    log_level: LogOpt = None,
) -> None:
    """Collect rounds into data/ + data/index.jsonl. Resumable: re-run the same command."""
    from cipherpeek.collector.config import SitesConfig, load_collector_config, load_sites
    from cipherpeek.collector.run import collect_run, open_session, parse_rounds

    _logging(log_level)
    cfg, sc = load_collector_config(config), load_sites(sites)
    wanted = _ids(only)
    if wanted:
        sc = SitesConfig(sites=tuple(sc.get(i) for i in wanted), spares=())
    with open_session(cfg, sc, data_dir()) as s:
        res = collect_run(
            s,
            env,
            mode_tag,
            parse_rounds(first_round, rounds),
            visits,
            unmonitored_visits,
            retry_exhausted,
        )
    typer.echo(
        f"done: {res.ok} ok of {res.attempts} attempts; quarantined {dict(res.quarantined)}; "
        f"exhausted {len(res.exhausted)}; blocked {res.blocked or 'none'}"
    )
    if res.exhausted or res.blocked:
        raise typer.Exit(2)


@collect_app.command("leakcheck")
def leakcheck_cmd(
    only: Annotated[str | None, typer.Option(help="comma-separated site ids (default all)")] = None,
    show_hosts: Annotated[
        bool, typer.Option(help="print non-page hosts to the terminal (never saved)")
    ] = False,
    out: Annotated[Path | None, typer.Option(help="results JSON path")] = None,
    config: ConfigOpt = None,
    sites: SitesOpt = None,
    log_level: LogOpt = None,
) -> None:
    """Net-log an idle browser + one visit per site; assert everything goes through SOCKS."""
    from cipherpeek.collector.config import load_collector_config, load_sites
    from cipherpeek.collector.leakcheck import run_leakcheck
    from cipherpeek.collector.run import open_session

    _logging(log_level)
    cfg, sc = load_collector_config(config), load_sites(sites)
    wanted = _ids(only)
    chosen = [sc.get(i) for i in wanted] if wanted else list(sc.sites)
    out = out or repo_root() / "results" / "phase3" / "leakcheck.json"
    with open_session(cfg, sc, data_dir()) as s:
        res = run_leakcheck(s, chosen, out, show_hosts)
    typer.echo(f"wrote {out}: {res['verdict']} {res['violations'] or ''}")
    if res["verdict"] != "PASS":
        raise typer.Exit(1)
