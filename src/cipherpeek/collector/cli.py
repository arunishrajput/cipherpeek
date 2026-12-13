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
    summarise: Annotated[
        Path | None, typer.Option(help="only rebuild the JSON from a saved run dir")
    ] = None,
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
    spare_ids = {x.id for x in sc.spares}
    if summarise:
        from cipherpeek.collector.probe import summarise_run

        res = summarise_run(summarise, candidates, spare_ids, out)
    else:
        with open_session(cfg, sc, data_dir()) as s:
            res = run_probe(s, env, candidates, spare_ids, out)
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


@data_app.callback(no_args_is_help=True)
def data_main() -> None:
    """Dataset report, packing for backup, and restore."""


DataDirOpt = Annotated[
    Path | None, typer.Option("--data-dir", help="data directory (default: <repo>/data)")
]


@data_app.command("report")
def report_cmd(
    mode_tag: Annotated[str, typer.Option("--mode-tag", help="dataset tag (m0)")] = "m0",
    env: Annotated[str | None, typer.Option("--env", help="only this env (default all)")] = None,
    min_ok: Annotated[int, typer.Option(help="OK traces each monitored site needs")] = 30,
    out_dir: Annotated[Path | None, typer.Option(help="default: results/dataset")] = None,
    data: DataDirOpt = None,
    sites: SitesOpt = None,
) -> None:
    """results/dataset/report_<tag>.json + PNGs from the index and trace files."""
    from cipherpeek.collector.config import load_sites
    from cipherpeek.collector.report import write_report

    root = repo_root()
    out = (out_dir or root / "results" / "dataset").resolve()
    rep = write_report(data or data_dir(), mode_tag, env, load_sites(sites), min_ok, out, root)
    c, t = rep["criteria"], rep["totals"]
    typer.echo(
        f"{t['ok']} OK of {t['attempts']} attempts; monitored sites with >= {min_ok}: "
        f"{c['monitored_sites_meeting_min_ok']}/{c['monitored_sites']}, in every round: "
        f"{c['monitored_sites_in_every_round']}/{c['monitored_sites']}; unmonitored with traces: "
        f"{c['unmonitored_sites_with_traces']}/{c['unmonitored_sites']}; criteria met: {c['met']}"
    )


@data_app.command("pack")
def pack_cmd(
    env: EnvOpt,
    mode_tag: Annotated[str, typer.Option("--mode-tag", help="dataset tag (m0)")] = "m0",
    data: DataDirOpt = None,
) -> None:
    """data/archives/cipherpeek-data-<tag>-<env>-<date>.tar.zst + .sha256 for a release asset."""
    from cipherpeek.collector.pack import pack

    d = data or data_dir()
    res = pack(d, mode_tag, env, d / "archives")
    typer.echo(
        f"{res['archive']} ({res['archive_bytes']} bytes, {res['files']} files, "
        f"{res['index_lines']} index lines)\nsha256 {res['sha256']}"
    )


@data_app.command("unpack")
def unpack_cmd(
    archive: Annotated[Path, typer.Argument(help="a .tar.zst made by `data pack`")],
    data: DataDirOpt = None,
) -> None:
    """Verify the sha256, extract, and merge index lines (no duplicates)."""
    from cipherpeek.collector.pack import unpack

    res = unpack(archive, data or data_dir())
    typer.echo(
        f"sha256 ok; {res['files_written']} files written, {res['files_identical']} already "
        f"present; {res['index_lines_merged']} of {res['index_lines']} index lines merged"
    )
