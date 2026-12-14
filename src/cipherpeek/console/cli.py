"""`cipherpeek console serve`: the dashboard backend on host :8080 (ARCHITECTURE §14)."""

import asyncio
import contextlib
import logging
from pathlib import Path
from typing import Annotated

import typer

from cipherpeek.common.logs import setup_logging

console_app = typer.Typer(help="The SOC dashboard: console backend + built UI.")

log = logging.getLogger(__name__)


@console_app.callback(no_args_is_help=True)
def main() -> None:
    """The dashboard (aggregates the observer, client and exit; launches judge visits)."""


@console_app.command("serve")
def serve(
    host: Annotated[str | None, typer.Option(help="bind address (default service.host)")] = None,
    port: Annotated[int | None, typer.Option(help="port (default service.port)")] = None,
    config: Annotated[
        Path | None, typer.Option("--config", help="console YAML (default configs/console.yaml)")
    ] = None,
    log_level: Annotated[str | None, typer.Option("--log-level")] = None,
) -> None:
    """Serve the dashboard at http://127.0.0.1:8080 (build the UI first with `make web`)."""
    from cipherpeek.console.config import load_console_config
    from cipherpeek.console.results import check_paths

    setup_logging(log_level)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per status poll otherwise
    cfg = load_console_config(config)
    check_paths(cfg.results)
    asyncio.run(_serve(cfg, host or cfg.service.host, port or cfg.service.port))


async def _serve(cfg, host: str, port: int) -> None:  # noqa: ANN001 - ConsoleConfig, lazily imported
    import httpx

    from cipherpeek.collector.config import load_sites
    from cipherpeek.common.paths import data_dir, repo_root, resolve
    from cipherpeek.common.serve import serve_until_signal
    from cipherpeek.console.api import create_console_app
    from cipherpeek.console.hub import Hub
    from cipherpeek.console.labels import IndexTruth
    from cipherpeek.console.links import Control, flush_loop, observer_ws_loop, status_loop
    from cipherpeek.console.stream import load_page_load_baseline
    from cipherpeek.console.visits import VisitWorker, demo_session

    loop = asyncio.get_running_loop()
    baseline = load_page_load_baseline(
        resolve(cfg.gauges.page_load_baseline), cfg.gauges.page_load_baseline
    )
    sites = load_sites()
    hub = Hub(cfg, IndexTruth(data_dir(), {s.id: s.kind for s in sites.sites}), baseline)
    http = httpx.AsyncClient(timeout=cfg.endpoints.http_timeout_s)
    worker = VisitWorker(demo_session, lambda ev: loop.call_soon_threadsafe(hub.on_visit_event, ev))
    worker.start()
    stop = asyncio.Event()
    ep, st = cfg.endpoints, cfg.stream
    tasks = [
        asyncio.create_task(observer_ws_loop(ep.observer_ws, st, hub, stop)),
        asyncio.create_task(status_loop(ep, st, http, hub, stop)),
        asyncio.create_task(flush_loop(st, hub, stop)),
    ]
    app = create_console_app(cfg, hub, Control(ep, http), worker, sites, repo_root())

    async def shutdown() -> None:
        stop.set()
        for t in tasks:
            t.cancel()
        for t in tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await t
        await http.aclose()
        await asyncio.to_thread(worker.stop)

    if baseline is None:
        log.info(
            "no %s yet: the TO gauge stays '—' (cipherpeek eval baselines)",
            cfg.gauges.page_load_baseline,
        )
    typer.echo(f"CipherPeek console: http://{host}:{port}")
    await serve_until_signal(app, host, port, shutdown)
