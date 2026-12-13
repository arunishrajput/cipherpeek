"""`cipherpeek observer …` commands."""

import asyncio
from pathlib import Path
from typing import Annotated

import typer

from cipherpeek.common.logs import setup_logging
from cipherpeek.common.serve import serve_until_signal
from cipherpeek.observer.config import load_observer_config

app = typer.Typer(help="The passive observer: capture, segmenter, recording API.")

ConfigOpt = Annotated[
    Path | None, typer.Option("--config", help="observer YAML (default: configs/observer.yaml)")
]
LogOpt = Annotated[str | None, typer.Option("--log-level", help="DEBUG, INFO, WARNING…")]


@app.callback(no_args_is_help=True)
def main() -> None:
    """The passive observer (sees only time, direction and length of tunnel packets)."""


@app.command()
def serve(config: ConfigOpt = None, log_level: LogOpt = None) -> None:
    """Capture the tunnel link and serve the observer API/WS (runs in the observer container)."""
    from cipherpeek.observer.api import create_observer_app
    from cipherpeek.observer.service import ObserverService

    setup_logging(log_level)
    cfg = load_observer_config(config)
    failed = False

    async def run() -> None:
        nonlocal failed
        service = ObserverService(cfg)
        await service.start()
        api = create_observer_app(service)
        await serve_until_signal(
            api, cfg.service.host, cfg.service.port, service.close, until=service.fatal
        )
        failed = service.fatal.done()
        if failed:
            reason = service.fatal.exception() or service.fatal.result()
            typer.echo(f"observer stopped: {reason!r}", err=True)

    asyncio.run(run())
    if failed:
        raise typer.Exit(1)  # compose restarts the observer (restart: on-failure)


@app.command("tail")
def tail_cmd(
    url: Annotated[
        str | None, typer.Option(help="WS URL (default: ws://127.0.0.1:<service.port>/ws/events)")
    ] = None,
    packets: Annotated[bool, typer.Option(help="one line per packet instead of per batch")] = False,
    count: Annotated[int | None, typer.Option(help="exit after this many messages")] = None,
    config: ConfigOpt = None,
) -> None:
    """Print live packet events and segment boundaries from the observer's WebSocket."""
    from cipherpeek.observer.tail import tail

    if url is None:
        url = f"ws://127.0.0.1:{load_observer_config(config).service.port}/ws/events"
    try:
        asyncio.run(tail(url, packets, count))
    except KeyboardInterrupt:
        pass
    except OSError as exc:
        typer.echo(f"cannot connect to {url}: {exc}", err=True)
        raise typer.Exit(1) from exc
