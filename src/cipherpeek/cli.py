"""The `cipherpeek` command-line entry point (typer). Later phases add sub-command groups."""

import typer

from cipherpeek import __version__
from cipherpeek.calibration.cli import calibrate_app
from cipherpeek.collector.cli import collect_app, data_app, demo_app
from cipherpeek.console.cli import console_app
from cipherpeek.eval.cli import eval_app, report_command
from cipherpeek.models.cli import models_app, train_command
from cipherpeek.morph.cli import mode2_app
from cipherpeek.observer.cli import app as observer_app
from cipherpeek.preflight.cli import preflight_command
from cipherpeek.tunnel.cli import app as tunnel_app

app = typer.Typer(help="CipherPeek: website fingerprinting attack and traffic-morphing defense.")
app.add_typer(tunnel_app, name="tunnel")
app.add_typer(observer_app, name="observer")
app.add_typer(collect_app, name="collect")
app.add_typer(data_app, name="data")
app.add_typer(models_app, name="models")
app.command("train")(train_command)
app.add_typer(eval_app, name="eval")
app.command("report")(report_command)
app.add_typer(demo_app, name="demo")
app.add_typer(console_app, name="console")
app.add_typer(mode2_app, name="mode2")
app.command("preflight")(preflight_command)
app.add_typer(calibrate_app, name="calibrate")


@app.callback()
def main() -> None:
    """CipherPeek command-line interface."""


@app.command()
def version() -> None:
    """Print the CipherPeek version."""
    typer.echo(f"cipherpeek {__version__}")
