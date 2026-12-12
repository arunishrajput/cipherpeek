"""The `cipherpeek` command-line entry point (typer). Later phases add sub-command groups."""

import typer

from cipherpeek import __version__

app = typer.Typer(help="CipherPeek: website fingerprinting attack and traffic-morphing defense.")


@app.callback()
def main() -> None:
    """CipherPeek command-line interface."""


@app.command()
def version() -> None:
    """Print the CipherPeek version."""
    typer.echo(f"cipherpeek {__version__}")
