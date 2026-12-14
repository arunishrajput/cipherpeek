"""One tunnel connection, shared by both ends (ARCHITECTURE §5–§6).

A `Session` owns the TLS stream to the peer: it is the single place frames are sent (one frame →
one `write()` → one TLS record) and received, and it holds the table of multiplexed `Stream`s.

Flow control (ADR-001, ARCHITECTURE §5): per-stream, per-direction credit. A sender may have at
most `flow.initial_window_bytes` of DATA payload unacknowledged; the receiver returns credit with
WINDOW frames once it has delivered `flow.update_threshold` bytes to its local socket. The tunnel
reader therefore never blocks on one stream, so a stalled browser socket cannot stall the others,
and per-stream buffering is bounded by the window.

Shaping (ARCHITECTURE §6.3): every frame a session sends goes through its `Shaper`, which applies
the current mode's policy (padding, splitting, cover traffic). CONTROL frames (mode switching,
§6.4) are decoded here and handed to the owner's `on_control` callback.
"""

import asyncio
import contextlib
import logging
import random
import socket
import ssl
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import Enum

from cipherpeek.tunnel import control
from cipherpeek.tunnel.config import KeepaliveConfig, TunnelConfig
from cipherpeek.tunnel.framing import (
    HEADER_LEN,
    Flags,
    Frame,
    FrameDecoder,
    FrameError,
    FrameType,
    decode_open,
    decode_open_err,
    decode_window,
    encode,
    encode_open,
    encode_window,
)
from cipherpeek.tunnel.policies import Policy
from cipherpeek.tunnel.policies.mode0 import Mode0Passthrough
from cipherpeek.tunnel.shaper import Shaper, is_activity

log = logging.getLogger(__name__)

_READ_SIZE = 65536  # I/O buffer size for tunnel reads; frames are decoded across any chunking


class Role(Enum):
    CLIENT = "client"
    EXIT = "exit"


class ProtocolError(Exception):
    """The peer broke the tunnel protocol; the session is torn down."""


class OpenFailed(Exception):
    """The exit could not open the stream. `code` is a SOCKS5 reply code."""

    def __init__(self, code: int) -> None:
        super().__init__(f"open failed (SOCKS5 reply {code})")
        self.code = code


# --- counters (ARCHITECTURE §6.5, EXPERIMENTS §3.4) --------------------------------------------


@dataclass
class DirectionCounters:
    """`wire` = every frame byte; `real` = header + payload of real (non-PAD) frames;
    `pad` = padding inside real frames; `dummy` = whole PAD frames. wire = real + pad + dummy.
    `delay_ms` = shaping delay added to frames this end sent, summed over `held` frames (only a
    slotted mode holds frames back; Modes 0 and 1 never do, so both stay 0). The mean hold per
    frame over an interval is Δdelay_ms / Δheld."""

    real: int = 0
    wire: int = 0
    pad: int = 0
    dummy: int = 0
    frames: int = 0
    delay_ms: float = 0.0
    held: int = 0

    def add(self, frame: Frame) -> None:
        n = frame.wire_len
        self.frames += 1
        self.wire += n
        if frame.type is FrameType.PAD:
            self.dummy += n
        else:
            self.real += n - frame.pad_len
            self.pad += frame.pad_len


@dataclass
class Counters:
    """Cumulative since process start. `up` = client→exit, `down` = exit→client, on both ends."""

    up: DirectionCounters = field(default_factory=DirectionCounters)
    down: DirectionCounters = field(default_factory=DirectionCounters)

    def as_dict(self) -> dict[str, int | float]:
        out: dict[str, int | float] = {}
        for name, d in (("up", self.up), ("down", self.down)):
            for key in ("real", "wire", "pad", "dummy", "frames"):
                out[f"{name}_{key}"] = getattr(d, key)
            out[f"{name}_delay_ms"] = round(d.delay_ms, 3)
            out[f"{name}_held"] = d.held
        return out


def tune_tunnel_socket(sock: socket.socket, ka: KeepaliveConfig) -> None:
    """TCP_NODELAY (frames leave immediately) and keepalive (detect a dead peer while idle)."""
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    idle_opt = getattr(socket, "TCP_KEEPIDLE", None) or getattr(socket, "TCP_KEEPALIVE", None)
    if idle_opt is not None:
        sock.setsockopt(socket.IPPROTO_TCP, idle_opt, ka.idle_s)
    if hasattr(socket, "TCP_KEEPINTVL"):
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, ka.interval_s)
    if hasattr(socket, "TCP_KEEPCNT"):
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, ka.count)


# --- streams -----------------------------------------------------------------------------------


class Stream:
    """One multiplexed connection: a local socket (browser on the client, site on the exit)
    pumped to and from the tunnel."""

    def __init__(self, session: "Session", stream_id: int) -> None:
        self.session = session
        self.id = stream_id
        self._credit = session.cfg.flow.initial_window_bytes  # DATA bytes we may still send
        self._credit_event = asyncio.Event()
        self._recv_outstanding = 0  # DATA bytes received but not yet credited back to the peer
        self._inbound: asyncio.Queue[bytes | None] = asyncio.Queue()  # None = peer's FIN
        self._remote_fin = False
        self._writer: asyncio.StreamWriter | None = None
        self._task: asyncio.Task[None] | None = None
        self.done: asyncio.Future[None] = asyncio.get_running_loop().create_future()

    @property
    def finished(self) -> bool:
        return self.done.done()

    def bind_task(self, task: asyncio.Task[None]) -> None:
        """The task currently driving this stream (connecting, then pumping); abort cancels it."""
        self._task = task

    def attach(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """Start pumping between the local socket and the tunnel."""
        self._writer = writer
        if self.finished:  # aborted while the local side was being set up
            writer.transport.abort()
            return
        self.bind_task(asyncio.create_task(self._run(reader, writer)))

    # frames from the peer (called synchronously by the session's reader; must never block)
    def on_data(self, payload: bytes, fin: bool) -> None:
        if self._remote_fin:
            log.warning("stream %d: DATA after FIN; aborting stream", self.id)
            self.abort(send_close=True)
            return
        if payload:
            window = self.session.cfg.flow.initial_window_bytes
            if self._recv_outstanding + len(payload) > window:
                log.warning("stream %d: peer exceeded its flow-control window", self.id)
                self.abort(send_close=True)
                return
            self._recv_outstanding += len(payload)
            self._inbound.put_nowait(payload)
        if fin:
            self._remote_fin = True
            self._inbound.put_nowait(None)

    def on_window(self, increment: int) -> None:
        self._credit += increment
        self._credit_event.set()

    async def _run(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        error: Exception | None = None
        try:
            async with asyncio.TaskGroup() as tg:
                tg.create_task(self._pump_out(reader))
                tg.create_task(self._pump_in(writer))
        except* Exception as eg:  # a local socket error, or the tunnel went away
            error = eg.exceptions[0]
        if error is None:
            self._finish()
        else:
            log.debug("stream %d: aborted (%r)", self.id, error)
            self.abort(send_close=True)

    async def _pump_out(self, reader: asyncio.StreamReader) -> None:
        """Local socket → tunnel, within the credit the peer has granted."""
        send = self.session.send
        max_payload = self.session.max_payload
        while True:
            while self._credit <= 0:
                self._credit_event.clear()
                await self._credit_event.wait()
            data = await reader.read(min(max_payload, self._credit))
            if not data:
                await send(Frame(FrameType.DATA, self.id, flags=Flags.FIN))
                return
            self._credit -= len(data)
            await send(Frame(FrameType.DATA, self.id, data))

    async def _pump_in(self, writer: asyncio.StreamWriter) -> None:
        """Tunnel → local socket, returning credit as data is delivered."""
        threshold = self.session.cfg.flow.update_threshold
        delivered = 0
        while True:
            chunk = await self._inbound.get()
            if chunk is None:
                if writer.can_write_eof():
                    writer.write_eof()
                return
            writer.write(chunk)
            await writer.drain()
            delivered += len(chunk)
            if delivered >= threshold:
                # Shrink our own bound *before* the peer can act on the credit.
                self._recv_outstanding -= delivered
                await self.session.send(Frame(FrameType.WINDOW, self.id, encode_window(delivered)))
                delivered = 0

    def _finish(self) -> None:
        if self.finished:
            return
        self.session.forget(self.id)
        if self._writer is not None:
            self._writer.close()
        self.done.set_result(None)

    def abort(self, *, send_close: bool) -> None:
        """Tear the stream down now; tell the peer with CLOSE if it doesn't know yet."""
        if self.finished:
            return
        self.session.forget(self.id)
        if self._task is not None and self._task is not asyncio.current_task():
            self._task.cancel()
        if self._writer is not None:
            self._writer.transport.abort()
        if send_close and not self.session.closed:
            with contextlib.suppress(ConnectionError, OSError):
                self.session.send_nowait(Frame(FrameType.CLOSE, self.id))
        self.done.set_result(None)


# --- the session -------------------------------------------------------------------------------

OpenHandler = Callable[[Stream, str, int], Awaitable[None]]
ControlHandler = Callable[["Session", control.AnyMessage], None]


class Session:
    def __init__(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        cfg: TunnelConfig,
        role: Role,
        counters: Counters,
        on_open: OpenHandler | None = None,
        policy: Policy | None = None,
        on_control: ControlHandler | None = None,
        rng: random.Random | None = None,
    ) -> None:
        if (role is Role.EXIT) != (on_open is not None):
            raise ValueError("the exit needs an OPEN handler; the client must not have one")
        self.cfg = cfg
        self.role = role
        self._reader = reader
        self._writer = writer
        self._max_frame = cfg.framing.max_frame_bytes
        self.max_payload = self._max_frame - HEADER_LEN
        self._decoder = FrameDecoder(self._max_frame)
        self._tx, self._rx = (
            (counters.up, counters.down) if role is Role.CLIENT else (counters.down, counters.up)
        )
        self._on_open = on_open
        self._on_control = on_control
        # The defense's randomness is deliberately unseeded: an observer must not predict it.
        self.shaper = Shaper(
            self._write_frame,
            policy or Mode0Passthrough(),
            rng or random.SystemRandom(),
            can_send_cover=lambda: writer.transport.get_write_buffer_size() == 0,
            role=role.value,
            write_cell=self._write_cell,
            account_delay=self._account_delay,
        )
        self.streams: dict[int, Stream] = {}
        self._pending_opens: dict[int, asyncio.Future[int]] = {}
        self._next_id = 1
        self.streams_total = 0
        self.closed = False

    # sending: every frame goes through the shaper, which calls _write_frame for each wire frame
    def send_nowait(self, frame: Frame) -> None:
        if self.closed:
            raise ConnectionError("tunnel session is closed")
        self.shaper.send(frame)

    def _write_frame(self, frame: Frame) -> None:
        if self.closed:
            raise ConnectionError("tunnel session is closed")
        data = encode(frame, self._max_frame)
        self._writer.write(data)  # exactly one write per frame -> one TLS record
        self._tx.add(frame)

    def _write_cell(self, frames: tuple[Frame, ...]) -> None:
        """One Mode 2 cell: its frames back to back in ONE write() -> one TLS record."""
        if self.closed:
            raise ConnectionError("tunnel session is closed")
        self._writer.write(b"".join(encode(f, self._max_frame) for f in frames))
        for f in frames:
            self._tx.add(f)

    def _account_delay(self, held_s: float, frames: int) -> None:
        self._tx.delay_ms += held_s * 1000
        self._tx.held += frames

    async def send(self, frame: Frame) -> None:
        self.send_nowait(frame)
        await self._writer.drain()

    def forget(self, stream_id: int) -> None:
        self.streams.pop(stream_id, None)

    # client side: open a stream through the exit
    async def open_stream(self, host: str, port: int, timeout: float) -> Stream:
        if self.role is not Role.CLIENT:
            raise RuntimeError("only the client opens streams")
        payload = encode_open(host, port)  # validates host/port before anything is sent
        sid = self._next_id
        self._next_id += 1
        stream = Stream(self, sid)
        fut: asyncio.Future[int] = asyncio.get_running_loop().create_future()
        self.streams[sid] = stream
        self._pending_opens[sid] = fut
        try:
            await self.send(Frame(FrameType.OPEN, sid, payload))
            code = await asyncio.wait_for(fut, timeout)
        except TimeoutError:
            stream.abort(send_close=not self.closed)
            raise OpenFailed(4) from None  # SOCKS5 "host unreachable"
        except BaseException:
            stream.abort(send_close=False)
            raise
        finally:
            self._pending_opens.pop(sid, None)
        if code:
            stream.abort(send_close=False)
            raise OpenFailed(code)
        self.streams_total += 1
        return stream

    # receiving
    async def run(self) -> None:
        """Read and dispatch frames until the connection ends, then tear everything down."""
        cover = asyncio.create_task(self.shaper.run())
        try:
            while True:
                data = await self._reader.read(_READ_SIZE)
                if not data:
                    log.info("tunnel peer closed the connection")
                    break
                for frame in self._decoder.feed(data):
                    self._rx.add(frame)
                    self.shaper.on_received(frame)
                    if is_activity(frame):
                        self.shaper.note_activity()
                    self._dispatch(frame)
        except (FrameError, ProtocolError) as exc:
            log.warning("tunnel protocol error, dropping session: %s", exc)
        except (ConnectionError, ssl.SSLError, OSError) as exc:
            log.info("tunnel connection lost: %r", exc)
        finally:
            cover.cancel()
            self.close()

    def _dispatch(self, f: Frame) -> None:
        t = f.type
        if t is FrameType.PAD:
            return
        if t is FrameType.CONTROL:
            try:
                msg = control.decode(f.payload)
            except control.ControlError as exc:
                raise ProtocolError(str(exc)) from None
            if self._on_control is None:
                raise ProtocolError(f"unexpected CONTROL {msg.op}")
            self._on_control(self, msg)
            return
        if t is FrameType.OPEN:
            self._handle_open(f)
            return
        if t is FrameType.OPEN_OK or t is FrameType.OPEN_ERR:
            if self.role is not Role.CLIENT:
                raise ProtocolError(f"{t.name} sent to the exit")
            fut = self._pending_opens.get(f.stream_id)
            if fut is not None and not fut.done():
                fut.set_result(0 if t is FrameType.OPEN_OK else decode_open_err(f.payload))
            return
        stream = self.streams.get(f.stream_id)
        if stream is None:
            return  # a frame racing a close we already processed
        if t is FrameType.DATA:
            stream.on_data(f.payload, bool(f.flags & Flags.FIN))
        elif t is FrameType.WINDOW:
            stream.on_window(decode_window(f.payload))
        elif t is FrameType.CLOSE:
            stream.abort(send_close=False)

    def _handle_open(self, f: Frame) -> None:
        if self._on_open is None:
            raise ProtocolError("OPEN sent to the client")
        if f.stream_id in self.streams:
            raise ProtocolError(f"duplicate stream id {f.stream_id}")
        host, port = decode_open(f.payload)
        stream = Stream(self, f.stream_id)
        self.streams[f.stream_id] = stream
        self.streams_total += 1
        stream.bind_task(asyncio.create_task(self._on_open(stream, host, port)))

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        for stream in list(self.streams.values()):
            stream.abort(send_close=False)
        for fut in self._pending_opens.values():
            if not fut.done():
                fut.set_exception(ConnectionError("tunnel lost"))
        with contextlib.suppress(Exception):
            self._writer.close()
