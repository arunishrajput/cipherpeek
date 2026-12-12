"""`cipherpeek tunnel …` commands."""

from pathlib import Path
from typing import Annotated

import typer

from cipherpeek.common import paths
from cipherpeek.tunnel.certs import CertPaths, generate_exit_cert
from cipherpeek.tunnel.config import load_tunnel_config

app = typer.Typer(help="The encrypted tunnel: certificates, client and exit.", no_args_is_help=True)

ConfigOpt = Annotated[
    Path | None, typer.Option("--config", help="tunnel YAML (default: configs/tunnel.yaml)")
]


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
