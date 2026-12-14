"""The tunnel exit (ARCHITECTURE §6.2): TLS 1.3 server on tunnelnet, demultiplexes streams and
opens the real connections to websites (DNS is resolved here). It shapes the downstream direction
in the mode the client asks for over CONTROL (ARCHITECTURE §6.4); each session starts in Mode 0."""

import asyncio
import contextlib
import errno
import logging
import socket
import ssl
import time
from typing import Any

from cipherpeek.tunnel import control, policies
from cipherpeek.tunnel.config import TunnelConfig
from cipherpeek.tunnel.framing import Frame, FrameType, encode_open_err
from cipherpeek.tunnel.session import (
    Counters,
    ProtocolError,
    Role,
    Session,
    Stream,
    tune_tunnel_socket,
)
from cipherpeek.tunnel.socks5 import Reply

log = logging.getLogger(__name__)


def reply_code_for(exc: BaseException) -> int:
    """Map an outbound connect failure to the SOCKS5 reply the browser will see."""
    if isinstance(exc, socket.gaierror):
        return Reply.HOST_UNREACHABLE
    if isinstance(exc, ConnectionRefusedError):
        return Reply.CONNECTION_REFUSED
    if isinstance(exc, TimeoutError):
        return Reply.HOST_UNREACHABLE
    if isinstance(exc, OSError) and exc.errno == errno.ENETUNREACH:
        return Reply.NETWORK_UNREACHABLE
    if isinstance(exc, OSError) and exc.errno == errno.EHOSTUNREACH:
        return Reply.HOST_UNREACHABLE
    return Reply.GENERAL_FAILURE


class ExitServer:
    def __init__(
        self,
        cfg: TunnelConfig,
        ssl_ctx: ssl.SSLContext,
        listen: tuple[str, int] | None = None,
        policy_book: policies.PolicyBook | None = None,
    ) -> None:
        self.cfg = cfg
        self._ssl = ssl_ctx
        self._listen = listen or (str(cfg.network.exit_ip), cfg.exit.tunnel_port)
        self.counters = Counters()
        self.policies = policy_book if policy_book is not None else policies.build(cfg)
        self.mode_switches = 0
        self.sessions: set[Session] = set()
        self.sessions_total = 0
        self.opens_ok = 0
        self.opens_failed = 0
        self._server: asyncio.Server | None = None
        self._started = time.monotonic()

    @property
    def port(self) -> int:
        assert self._server is not None, "not started"
        return self._server.sockets[0].getsockname()[1]

    async def start(self) -> None:
        host, port = self._listen
        self._server = await asyncio.start_server(
            self._on_tunnel,
            host,
            port,
            ssl=self._ssl,
            ssl_handshake_timeout=self.cfg.exit.tls_handshake_timeout_s,
        )
        log.info("exit listening on %s:%d (TLS 1.3)", host, self.port)

    async def close(self) -> None:
        if self._server is not None:
            self._server.close()
        for s in list(self.sessions):
            s.close()
        if self._server is not None:
            await self._server.wait_closed()

    async def _on_tunnel(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        tune_tunnel_socket(writer.get_extra_info("socket"), self.cfg.keepalive)
        session = Session(
            reader,
            writer,
            self.cfg,
            Role.EXIT,
            self.counters,
            on_open=self._open,
            policy=self.policies[0],
            on_control=self._on_control,
        )
        self.sessions.add(session)
        self.sessions_total += 1
        log.info("tunnel session started (%d active)", len(self.sessions))
        try:
            await session.run()
        finally:
            self.sessions.discard(session)
            log.info("tunnel session ended (%d active)", len(self.sessions))

    def _on_control(self, session: Session, msg: control.AnyMessage) -> None:
        if isinstance(msg, control.Template):
            try:
                if not session.shaper.on_template(msg):
                    log.warning("ignored a Mode 2 template message (not in that mode)")
            except ValueError as exc:  # a template the book doesn't have: a bug
                raise ProtocolError(str(exc)) from None
            return
        if not isinstance(msg, control.SetMode):
            raise ProtocolError(f"the client may not send {msg.op}")
        policy = self.policies.lookup(msg.mode, msg.config_id)
        error: control.ErrorCode | None = None
        if msg.mode not in self.policies:
            error = "unsupported_mode"
        elif policy is None:
            error = "config_mismatch"
        else:
            assert policy is not None
            session.shaper.set_policy(policy)  # the ack below already goes out in the new mode
            self.mode_switches += 1
            log.info("session switched to mode %d (%s)", policy.mode, policy.mode_tag)
        if error is not None:
            log.warning("refused mode %d (%s)", msg.mode, error)
        current = session.shaper.policy
        ack = control.Ack(
            seq=msg.seq,
            ok=error is None,
            mode=current.mode,
            config_id=current.config_id,
            error=error,
        )
        session.send_nowait(control.encode(ack))

    async def _open(self, stream: Stream, host: str, port: int) -> None:
        session = stream.session
        log.debug("stream %d: connecting to %s:%d", stream.id, host, port)
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(
                    host, port, happy_eyeballs_delay=self.cfg.exit.happy_eyeballs_delay_s
                ),
                self.cfg.exit.connect_timeout_s,
            )
        except Exception as exc:  # any connect failure becomes an OPEN_ERR for this stream only
            code = reply_code_for(exc)
            log.debug("stream %d: connect failed (%r) -> SOCKS reply %d", stream.id, exc, code)
            self.opens_failed += 1
            stream.abort(send_close=False)  # OPEN_ERR, not CLOSE, tells the client
            if not session.closed:
                with contextlib.suppress(ConnectionError, OSError):
                    await session.send(Frame(FrameType.OPEN_ERR, stream.id, encode_open_err(code)))
            return
        if stream.finished or session.closed:  # the client gave up while we were connecting
            writer.transport.abort()
            return
        self.opens_ok += 1
        try:
            await session.send(Frame(FrameType.OPEN_OK, stream.id))
        except (ConnectionError, OSError):
            writer.transport.abort()
            return
        stream.attach(reader, writer)

    def stats(self) -> dict[str, Any]:
        modes = sorted({s.shaper.policy.mode_tag for s in self.sessions})
        return {
            "role": "exit",
            "modes": modes,  # the mode tag of each active session (normally one)
            "mode_switches": self.mode_switches,
            "shaping": {
                "cover_sent": sum(s.shaper.cover_sent for s in self.sessions),
                "cover_skipped": sum(s.shaper.cover_skipped for s in self.sessions),
            },
            "mode2": [s.shaper.endpoint.status() for s in self.sessions if s.shaper.endpoint],
            "uptime_s": round(time.monotonic() - self._started, 3),
            "listen": f"{self._listen[0]}:{self._listen[1]}",
            "sessions": {"active": len(self.sessions), "total": self.sessions_total},
            "streams": {
                "active": sum(len(s.streams) for s in self.sessions),
                "opens_ok": self.opens_ok,
                "opens_failed": self.opens_failed,
            },
            "counters": self.counters.as_dict(),
        }
