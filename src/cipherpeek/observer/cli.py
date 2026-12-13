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


LOCALHOST = "127.0.0.1"


@app.command()
def serve(
    source: Annotated[
        str,
        typer.Option(
            help="live: capture the tunnel (the observer container). replay: no capture at all, "
            "play stored traces (the host-only fallback, works with Docker stopped)"
        ),
    ] = "live",
    playlist: Annotated[
        Path | None,
        typer.Option(help="replay: a playlist file (cipherpeek demo playlist) to start playing"),
    ] = None,
    speed: Annotated[float | None, typer.Option(help="replay speed (default replay.speed)")] = None,
    loop: Annotated[bool, typer.Option(help="replay: start over at the end")] = False,
    models: Annotated[bool, typer.Option(help="load the configs/live.yaml models")] = True,
    host: Annotated[
        str | None,
        typer.Option(help=f"bind address (default: service.host live, {LOCALHOST} for replay)"),
    ] = None,
    config: ConfigOpt = None,
    log_level: LogOpt = None,
) -> None:
    """Serve the observer API/WS: live capture of the tunnel link, or replay of stored traces."""
    from cipherpeek.observer.api import create_observer_app
    from cipherpeek.observer.inference import load_bank
    from cipherpeek.observer.replay import load_playlist
    from cipherpeek.observer.service import SOURCE_LIVE, SOURCES, ObserverService

    if source not in SOURCES:
        raise typer.BadParameter(f"--source must be one of {SOURCES}")
    if playlist is not None and source != "replay":
        raise typer.BadParameter("--playlist needs --source replay")
    setup_logging(log_level)
    cfg = load_observer_config(config)
    bind = host or (cfg.service.host if source == SOURCE_LIVE else LOCALHOST)
    failed = False

    async def run() -> None:
        nonlocal failed
        bank = load_bank(cfg) if models else None
        service = ObserverService(cfg, capture=source == SOURCE_LIVE, bank=bank)
        await service.start()
        if playlist is not None:
            await service.set_source(
                "replay", service.make_replay(load_playlist(playlist), speed, loop)
            )
        api = create_observer_app(service)
        await serve_until_signal(api, bind, cfg.service.port, service.close, until=service.fatal)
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
