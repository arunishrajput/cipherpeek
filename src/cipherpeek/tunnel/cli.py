"""`cipherpeek tunnel …` commands."""

import asyncio
from pathlib import Path
from typing import Annotated

import typer

from cipherpeek.common import paths
from cipherpeek.common.logs import setup_logging
from cipherpeek.common.serve import serve_until_signal
from cipherpeek.tunnel.certs import (
    CertPaths,
    client_context,
    generate_exit_cert,
    read_fingerprint,
    server_context,
)
from cipherpeek.tunnel.config import TunnelConfig, load_tunnel_config

app = typer.Typer(help="The encrypted tunnel: certificates, client and exit.", no_args_is_help=True)

ConfigOpt = Annotated[
    Path | None, typer.Option("--config", help="tunnel YAML (default: configs/tunnel.yaml)")
]
CertsOpt = Annotated[
    Path | None, typer.Option("--certs-dir", help="certificate dir (default: certs.dir)")
]
LogOpt = Annotated[str | None, typer.Option("--log-level", help="DEBUG, INFO, WARNING…")]


def _certs(cfg: TunnelConfig, certs_dir: Path | None) -> CertPaths:
    return CertPaths(paths.resolve(certs_dir or cfg.certs.dir))


@app.command()
def client(config: ConfigOpt = None, certs_dir: CertsOpt = None, log_level: LogOpt = None) -> None:
    """Run the tunnel client: SOCKS5 + one pinned TLS 1.3 tunnel + control API."""
    from cipherpeek.tunnel.client import TunnelClient
    from cipherpeek.tunnel.control_api import create_client_app

    setup_logging(log_level)
    cfg = load_tunnel_config(config)
    certs = _certs(cfg, certs_dir)
    ctx, pin = client_context(certs.cert), read_fingerprint(certs.fingerprint)

    async def main() -> None:
        tunnel = TunnelClient(cfg, ctx, pin)
        await tunnel.start()
        api = create_client_app(tunnel)
        await serve_until_signal(
            api, cfg.client.control_host, cfg.client.control_port, tunnel.close
        )

    asyncio.run(main())


@app.command("exit")
def exit_(config: ConfigOpt = None, certs_dir: CertsOpt = None, log_level: LogOpt = None) -> None:
    """Run the tunnel exit: TLS 1.3 listener on tunnelnet + stats API."""
    from cipherpeek.tunnel.control_api import create_exit_app
    from cipherpeek.tunnel.exit import ExitServer

    setup_logging(log_level)
    cfg = load_tunnel_config(config)
    certs = _certs(cfg, certs_dir)
    ctx = server_context(certs.cert, certs.key)

    async def main() -> None:
        server = ExitServer(cfg, ctx)
        await server.start()
        api = create_exit_app(server)
        await serve_until_signal(api, cfg.exit.stats_host, cfg.exit.stats_port, server.close)

    asyncio.run(main())


@app.command("gen-certs")
def gen_certs(
    config: ConfigOpt = None,
    out: Annotated[Path | None, typer.Option(help="output dir (default: certs.dir)")] = None,
    force: Annotated[bool, typer.Option(help="replace existing certificates")] = False,
    if_missing: Annotated[
        bool, typer.Option("--if-missing", help="succeed without changes if certs exist")
    ] = False,
) -> None:
    """Create the exit's self-signed ECDSA P-256 certificate and its pinned fingerprint."""
    cfg = load_tunnel_config(config)
    out_dir = paths.resolve(out or cfg.certs.dir)
    if if_missing and not force and CertPaths(out_dir).exist():
        typer.echo(f"certificates already present in {out_dir}")
        return
    try:
        created = generate_exit_cert(
            out_dir,
            cfg.certs.common_name,
            cfg.network.exit_ip,
            cfg.certs.validity_days,
            force=force,
        )
    except FileExistsError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    fp = created.fingerprint.read_text(encoding="ascii").strip()
    typer.echo(f"wrote {created.cert}, {created.key} (0600), {created.fingerprint}")
    typer.echo(f"sha256 fingerprint: {fp}")
