"""The tunnel client (ARCHITECTURE §6.1): SOCKS5 server for the browser, and ONE persistent TLS
connection to the exit that carries every stream. On tunnel loss, open streams fail cleanly and
the client reconnects with exponential backoff."""

import asyncio
import contextlib
import logging
import random
import ssl
import time
from typing import Any

from cipherpeek.tunnel import socks5
from cipherpeek.tunnel.certs import PinMismatchError, verify_pin
from cipherpeek.tunnel.config import TunnelConfig
from cipherpeek.tunnel.framing import FrameError
from cipherpeek.tunnel.session import Counters, OpenFailed, Role, Session, tune_tunnel_socket

log = logging.getLogger(__name__)

SUPPORTED_MODES = frozenset({0})  # Modes 1 and 2 arrive in Phases 7 and 9


class TunnelClient:
    def __init__(
        self,
        cfg: TunnelConfig,
        ssl_ctx: ssl.SSLContext,
        pinned_fingerprint: str,
        exit_addr: tuple[str, int] | None = None,
        socks_listen: tuple[str, int] | None = None,
    ) -> None:
        self.cfg = cfg
        self._ssl = ssl_ctx
        self._pin = pinned_fingerprint
        self.exit_addr = exit_addr or (str(cfg.network.exit_ip), cfg.exit.tunnel_port)
        self._socks_listen = socks_listen or (cfg.client.socks_host, cfg.client.socks_port)
        self.counters = Counters()
        self.mode = 0
        self.session: Session | None = None
        self._connected = asyncio.Event()
        self._socks: asyncio.Server | None = None
        self._maintainer: asyncio.Task[None] | None = None
        self._handlers: set[asyncio.Task[Any]] = set()
        self._closing = False
        self.connects = 0
        self.connected_since: float | None = None
        self.last_error: str | None = None
        self.streams_total = 0
        self._started = time.monotonic()

    # lifecycle
    async def start(self) -> None:
        host, port = self._socks_listen
        self._socks = await asyncio.start_server(self._on_socks, host, port)
        log.info("SOCKS5 listening on %s:%d", host, self.socks_port)
        self._maintainer = asyncio.create_task(self._maintain_tunnel())

    @property
    def socks_port(self) -> int:
        assert self._socks is not None, "not started"
        return self._socks.sockets[0].getsockname()[1]

    @property
    def connected(self) -> bool:
        return self._connected.is_set()

    async def wait_connected(self, timeout: float) -> None:
        await asyncio.wait_for(self._connected.wait(), timeout)

    async def close(self) -> None:
        self._closing = True
        if self._socks is not None:
            self._socks.close()
        if self._maintainer is not None:
            self._maintainer.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._maintainer
        if self.session is not None:
            self.session.close()
        for task in list(self._handlers):
            task.cancel()
        if self._handlers:
            await asyncio.gather(*self._handlers, return_exceptions=True)

    # the one tunnel connection
    async def _connect(self) -> Session:
        host, port = self.exit_addr
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port, ssl=self._ssl),
            self.cfg.client.tunnel_connect_timeout_s,
        )
        try:
            verify_pin(writer.get_extra_info("ssl_object"), self._pin)
            tune_tunnel_socket(writer.get_extra_info("socket"), self.cfg.keepalive)
        except BaseException:
            writer.transport.abort()
            raise
        return Session(reader, writer, self.cfg, Role.CLIENT, self.counters)

    async def _maintain_tunnel(self) -> None:
        cfg = self.cfg.client
        delay = cfg.reconnect_initial_s
        while not self._closing:
            try:
                session = await self._connect()
            except (OSError, ssl.SSLError, TimeoutError, PinMismatchError) as exc:
                self.last_error = f"{type(exc).__name__}: {exc}"
                log.warning("tunnel connect to %s:%d failed: %s", *self.exit_addr, self.last_error)
            else:
                self.session = session
                self.connects += 1
                self.connected_since = time.time()
                self.last_error = None
                delay = cfg.reconnect_initial_s
                self._connected.set()
                log.info("tunnel connected to %s:%d (connect #%d)", *self.exit_addr, self.connects)
                try:
                    await session.run()
                finally:
                    self._connected.clear()
                    self.connected_since = None
                    self.last_error = "tunnel connection lost"
            if self._closing:
                break
            await asyncio.sleep(delay * random.uniform(0.5, 1.0))  # jitter avoids lockstep retries
            delay = min(delay * 2, cfg.reconnect_max_s)

    # one browser connection
    async def _on_socks(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        assert task is not None
        self._handlers.add(task)
        try:
            await self._serve_socks(reader, writer)
        except Exception as exc:  # never let one browser connection disturb the others
            log.debug("SOCKS connection ended with %r", exc)
        finally:
            self._handlers.discard(task)
            writer.close()  # no-op if the stream already closed or aborted it

    async def _serve_socks(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        cfg = self.cfg.client
        try:
            host, port = await asyncio.wait_for(
                socks5.read_request(reader, writer), cfg.socks_handshake_timeout_s
            )
        except (socks5.Socks5Error, TimeoutError, asyncio.IncompleteReadError) as exc:
            log.debug("SOCKS handshake rejected: %s", exc)
            return
        try:
            await self.wait_connected(cfg.tunnel_wait_s)
            session = self.session
            assert session is not None
            stream = await session.open_stream(host, port, cfg.open_timeout_s)
        except OpenFailed as exc:
            socks5.reply(writer, exc.code)
            return
        except (TimeoutError, ConnectionError, FrameError) as exc:
            log.debug("SOCKS request could not be opened: %r", exc)
            socks5.reply(writer, socks5.Reply.GENERAL_FAILURE)
            return
        self.streams_total += 1
        socks5.reply(writer, socks5.Reply.SUCCEEDED)  # written before any stream data
        stream.attach(reader, writer)
        await stream.done

    # control-plane views
    def status(self) -> dict[str, Any]:
        session = self.session
        return {
            "role": "client",
            "mode": self.mode,
            "supported_modes": sorted(SUPPORTED_MODES),
            "uptime_s": round(time.monotonic() - self._started, 3),
            "tunnel": {
                "state": "connected" if self.connected else "connecting",
                "exit": f"{self.exit_addr[0]}:{self.exit_addr[1]}",
                "connects": self.connects,
                "connected_since": self.connected_since,
                "last_error": self.last_error,
            },
            "streams": {
                "active": len(session.streams) if session and not session.closed else 0,
                "total": self.streams_total,
            },
            "counters": self.counters.as_dict(),
        }
