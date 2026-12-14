"""The tunnel client (ARCHITECTURE §6.1): SOCKS5 server for the browser, and ONE persistent TLS
connection to the exit that carries every stream. On tunnel loss, open streams fail cleanly and
the client reconnects with exponential backoff.

Mode switching (ARCHITECTURE §6.4): `set_mode` swaps the client's policy at once and asks the exit
to follow with CONTROL `set_mode`; the exit acknowledges. The client's mode survives reconnects:
every session starts in Mode 0 at both ends, so after a reconnect the client re-sends its mode
before any stream is opened on the new session."""

import asyncio
import contextlib
import logging
import random
import ssl
import time
from typing import Any

from cipherpeek.tunnel import control, policies, socks5
from cipherpeek.tunnel.certs import PinMismatchError, verify_pin
from cipherpeek.tunnel.config import TunnelConfig
from cipherpeek.tunnel.framing import FrameError
from cipherpeek.tunnel.policies import Policy
from cipherpeek.tunnel.session import (
    Counters,
    OpenFailed,
    ProtocolError,
    Role,
    Session,
    tune_tunnel_socket,
)

log = logging.getLogger(__name__)


class ModeError(Exception):
    """A mode switch that did not complete. `status` is the HTTP status the control API returns."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


class TunnelClient:
    def __init__(
        self,
        cfg: TunnelConfig,
        ssl_ctx: ssl.SSLContext,
        pinned_fingerprint: str,
        exit_addr: tuple[str, int] | None = None,
        socks_listen: tuple[str, int] | None = None,
        policy_book: policies.PolicyBook | None = None,
    ) -> None:
        self.cfg = cfg
        self._ssl = ssl_ctx
        self._pin = pinned_fingerprint
        self.exit_addr = exit_addr or (str(cfg.network.exit_ip), cfg.exit.tunnel_port)
        self._socks_listen = socks_listen or (cfg.client.socks_host, cfg.client.socks_port)
        self.counters = Counters()
        self.policies = policy_book if policy_book is not None else policies.build(cfg)
        self.policy: Policy = self.policies[0]
        self.exit_mode: tuple[int, str | None] | None = None  # what the exit acknowledged
        self._seq = 0
        self._acks: dict[int, asyncio.Future[control.Ack]] = {}
        self._mode_lock = asyncio.Lock()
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
        return Session(
            reader,
            writer,
            self.cfg,
            Role.CLIENT,
            self.counters,
            policy=self.policy,
            on_control=self._on_control,
        )

    # --- mode switching -----------------------------------------------------------------------

    @property
    def mode(self) -> int:
        return self.policy.mode

    @property
    def synced(self) -> bool:
        return self.connected and self.exit_mode == (self.policy.mode, self.policy.config_id)

    def _on_control(self, session: Session, msg: control.AnyMessage) -> None:
        if not isinstance(msg, control.Ack):
            raise ProtocolError(f"the exit may not send {msg.op}")
        if session is self.session:
            self.exit_mode = (msg.mode, msg.config_id)
        fut = self._acks.get(msg.seq)
        if fut is not None and not fut.done():
            fut.set_result(msg)

    def _send_set_mode(self, session: Session, policy: Policy) -> asyncio.Future[control.Ack]:
        """Send CONTROL set_mode now (synchronously, so it precedes any later frame)."""
        self._seq += 1
        seq = self._seq
        fut: asyncio.Future[control.Ack] = asyncio.get_running_loop().create_future()
        self._acks[seq] = fut
        fut.add_done_callback(lambda _: self._acks.pop(seq, None))
        msg = control.SetMode(seq=seq, mode=policy.mode, config_id=policy.config_id)
        session.send_nowait(control.encode(msg))
        return fut

    async def set_mode(self, mode: int, config_id: str | None = None) -> None:
        """Switch both ends to `mode` (its default policy, or the variant `config_id`: a Mode 2
        operating point), live. Raises ModeError if it isn't available or the exit refuses or
        doesn't answer (the client then keeps the mode and re-syncs on reconnect)."""
        policy = self.policies.lookup(mode, config_id)
        if policy is None:
            what = f"mode {mode}" if config_id is None else f"mode {mode} config {config_id}"
            raise ModeError(409, f"{what} is not available in this build")
        async with self._mode_lock:
            previous, self.policy = self.policy, policy
            session = self.session
            if session is None or session.closed:
                return  # not connected: the next session starts by sending this mode
            session.shaper.set_policy(policy)
            fut = self._send_set_mode(session, policy)
            try:
                ack = await asyncio.wait_for(fut, self.cfg.shaping.control_ack_timeout_s)
            except TimeoutError:
                raise ModeError(504, "the exit did not acknowledge the mode switch") from None
            if not ack.ok:
                self.policy = previous
                session.shaper.set_policy(previous)
                raise ModeError(409, f"the exit refused mode {mode}: {ack.error}")
            log.info("mode %d (%s) active at both ends", policy.mode, policy.mode_tag)

    def _resync(self, session: Session) -> None:
        """A new session: both ends are in Mode 0; send the client's mode before anything else."""
        self.exit_mode = (0, None)
        policy = self.policy
        if policy.mode == 0:
            return
        fut = self._send_set_mode(session, policy)

        def done(f: asyncio.Future[control.Ack]) -> None:
            if f.cancelled() or f.exception() is not None or not f.result().ok:
                log.warning("mode %d not re-applied at the exit after reconnect", policy.mode)

        fut.add_done_callback(done)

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
                self._resync(session)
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
        live = session is not None and not session.closed
        policy = self.policy
        return {
            "role": "client",
            "mode": policy.mode,
            "mode_client": policy.mode,
            "mode_exit": self.exit_mode[0] if self.connected and self.exit_mode else None,
            "config_id": policy.config_id,
            "mode_tag": policy.mode_tag,
            "synced": self.synced,
            "supported_modes": sorted(self.policies),
            "variants": [
                {
                    "mode": p.mode,
                    "config_id": cid,
                    "mode_tag": p.mode_tag,
                    "point": getattr(p, "point", None),
                    "default": self.policies[p.mode] is p,
                }
                for cid, p in self.policies.variants.items()
            ],
            "shaping": {
                "cover_sent": session.shaper.cover_sent if live else 0,
                "cover_skipped": session.shaper.cover_skipped if live else 0,
            },
            # Operator-side only (never on the wire, never to the observer): the current page
            # load's template and progress in Mode 2.
            "mode2": session.shaper.endpoint.status()
            if live and session.shaper.endpoint is not None
            else None,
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
