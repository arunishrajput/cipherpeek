"""Run a FastAPI app with uvicorn *inside* an existing asyncio event loop, next to other services
(e.g. the tunnel), and shut everything down cleanly on SIGINT/SIGTERM."""

import asyncio
import contextlib
import logging
import signal
from collections.abc import Awaitable, Callable, Iterator

import uvicorn

log = logging.getLogger(__name__)


class _EmbeddedServer(uvicorn.Server):
    """uvicorn would install its own signal handlers and re-raise the signal after serving, which
    kills the process before the caller's shutdown runs. The host process owns signals instead."""

    @contextlib.contextmanager
    def capture_signals(self) -> Iterator[None]:
        yield


async def serve_until_signal(
    app: object,
    host: str,
    port: int,
    on_shutdown: Callable[[], Awaitable[None]],
    until: asyncio.Future[object] | None = None,
) -> None:
    """Serve until SIGINT/SIGTERM, or until `until` completes (e.g. a service's fatal error)."""
    config = uvicorn.Config(
        app, host=host, port=port, log_level="warning", access_log=False, lifespan="off"
    )
    server = _EmbeddedServer(config)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)

    serve_task = asyncio.create_task(server.serve())
    stop_task = asyncio.create_task(stop.wait())
    waiting: set[asyncio.Future[object]] = {serve_task, stop_task}
    if until is not None:
        waiting.add(until)
    try:
        await asyncio.wait(waiting, return_when=asyncio.FIRST_COMPLETED)
        if stop.is_set():
            log.info("shutdown signal received")
        elif until is not None and until.done():
            log.error("stopping: the service reported a fatal error")
        server.should_exit = True
        await serve_task
    finally:
        stop_task.cancel()
        await on_shutdown()
