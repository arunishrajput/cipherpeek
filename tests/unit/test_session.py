"""Session protocol rules, driven by a scripted raw peer over a socketpair (no TLS needed)."""

import asyncio
import socket
from collections.abc import AsyncIterator
from dataclasses import dataclass

import pytest

from cipherpeek.tunnel.config import TunnelConfig, load_tunnel_config
from cipherpeek.tunnel.framing import (
    Flags,
    Frame,
    FrameDecoder,
    FrameType,
    decode_open,
    encode,
    encode_open,
    encode_window,
)
from cipherpeek.tunnel.session import Counters, OpenFailed, Role, Session, Stream

WINDOW = 4096


def cfg() -> TunnelConfig:
    base = load_tunnel_config()
    return base.model_copy(
        update={"flow": base.flow.model_copy(update={"initial_window_bytes": WINDOW})}
    )


@dataclass
class Peer:
    reader: asyncio.StreamReader
    writer: asyncio.StreamWriter
    decoder: FrameDecoder

    def send(self, frame: Frame) -> None:
        self.writer.write(encode(frame))

    def send_raw(self, data: bytes) -> None:
        self.writer.write(data)

    async def recv(self, timeout: float = 2.0) -> Frame:
        async with asyncio.timeout(timeout):
            while True:
                frames = self.decoder.feed(await self.reader.read(65536) or b"")
                if frames:
                    assert len(frames) == 1, frames
                    return frames[0]


@dataclass
class Harness:
    session: Session
    counters: Counters
    peer: Peer
    run: asyncio.Task[None]


async def make(role: Role, on_open=None) -> Harness:
    a, b = socket.socketpair()
    r1, w1 = await asyncio.open_connection(sock=a)
    r2, w2 = await asyncio.open_connection(sock=b)
    counters = Counters()
    session = Session(r1, w1, cfg(), role, counters, on_open=on_open)
    return Harness(
        session, counters, Peer(r2, w2, FrameDecoder()), asyncio.create_task(session.run())
    )


@pytest.fixture
async def client() -> AsyncIterator[Harness]:
    h = await make(Role.CLIENT)
    yield h
    h.session.close()
    h.peer.writer.close()
    await asyncio.gather(h.run, return_exceptions=True)


async def open_attached(h: Harness) -> tuple[Stream, asyncio.StreamReader, asyncio.StreamWriter]:
    """Open stream via the scripted exit, attach it to a fake browser socket."""
    task = asyncio.create_task(h.session.open_stream("example.com", 443, timeout=2))
    opened = await h.peer.recv()
    assert opened.type is FrameType.OPEN
    assert decode_open(opened.payload) == ("example.com", 443)
    h.peer.send(Frame(FrameType.OPEN_OK, opened.stream_id))
    stream = await task
    local, browser = socket.socketpair()
    lr, lw = await asyncio.open_connection(sock=local)
    br, bw = await asyncio.open_connection(sock=browser)
    stream.attach(lr, lw)
    return stream, br, bw


async def test_open_err_and_timeout_surface_socks_codes(client: Harness) -> None:
    task = asyncio.create_task(client.session.open_stream("a.example", 80, timeout=2))
    opened = await client.peer.recv()
    client.peer.send(Frame(FrameType.OPEN_ERR, opened.stream_id, b"\x05"))
    with pytest.raises(OpenFailed) as err:
        await task
    assert err.value.code == 5

    task = asyncio.create_task(client.session.open_stream("b.example", 80, timeout=0.2))
    opened = await client.peer.recv()  # the exit never answers...
    with pytest.raises(OpenFailed) as timeout:
        await task
    assert timeout.value.code == 4
    closed = await client.peer.recv()  # ...so the client withdraws the stream
    assert (closed.type, closed.stream_id) == (FrameType.CLOSE, opened.stream_id)
    assert not client.session.streams


async def test_data_flows_and_credit_is_returned(client: Harness) -> None:
    stream, br, bw = await open_attached(client)
    chunk = b"z" * (WINDOW // 2)
    client.peer.send(Frame(FrameType.DATA, stream.id, chunk))
    assert await br.readexactly(len(chunk)) == chunk
    credit = await client.peer.recv()  # half the window delivered -> WINDOW back
    assert credit.type is FrameType.WINDOW and credit.payload == encode_window(len(chunk))

    bw.write(b"up")  # browser -> tunnel
    up = await client.peer.recv()
    assert (up.type, up.stream_id, up.payload) == (FrameType.DATA, stream.id, b"up")


async def test_sender_respects_peer_window(client: Harness) -> None:
    stream, _br, bw = await open_attached(client)
    bw.write(b"u" * (WINDOW * 3))
    got = 0
    with pytest.raises(TimeoutError):
        while True:
            f = await client.peer.recv(timeout=0.3)
            got += len(f.payload)
    assert got == WINDOW  # stops exactly at the granted credit
    client.peer.send(Frame(FrameType.WINDOW, stream.id, encode_window(WINDOW)))
    more = await client.peer.recv()
    assert more.type is FrameType.DATA and len(more.payload) > 0


async def test_peer_exceeding_window_gets_the_stream_closed(client: Harness) -> None:
    stream, br, _bw = await open_attached(client)
    client.peer.send(Frame(FrameType.DATA, stream.id, b"a" * WINDOW))
    client.peer.send(Frame(FrameType.DATA, stream.id, b"b"))  # 1 byte past the window
    f = await client.peer.recv()
    while f.type is FrameType.WINDOW:
        f = await client.peer.recv()
    assert (f.type, f.stream_id) == (FrameType.CLOSE, stream.id)
    assert stream.finished and stream.id not in client.session.streams


async def test_data_after_fin_gets_the_stream_closed(client: Harness) -> None:
    stream, br, _bw = await open_attached(client)
    client.peer.send(Frame(FrameType.DATA, stream.id, b"bye", Flags.FIN))
    assert await br.read(-1) == b"bye"  # FIN is delivered as a half-close to the browser
    client.peer.send(Frame(FrameType.DATA, stream.id, b"late"))
    f = await client.peer.recv()
    assert (f.type, f.stream_id) == (FrameType.CLOSE, stream.id)


async def test_close_from_peer_aborts_the_local_socket(client: Harness) -> None:
    stream, br, _bw = await open_attached(client)
    client.peer.send(Frame(FrameType.CLOSE, stream.id))
    async with asyncio.timeout(2):
        with pytest.raises(ConnectionError):
            while await br.read(65536):
                pass
            raise ConnectionResetError  # a clean EOF is also acceptable
    assert stream.finished


async def test_frames_for_unknown_streams_are_ignored(client: Harness) -> None:
    client.peer.send(Frame(FrameType.DATA, 999, b"stray"))
    client.peer.send(Frame(FrameType.WINDOW, 999, encode_window(10)))
    client.peer.send(Frame(FrameType.CLOSE, 999))
    await asyncio.sleep(0.1)
    assert not client.session.closed


@pytest.mark.parametrize(
    "bad",
    [
        encode(Frame(FrameType.OPEN, 1, encode_open("x.example", 1))),  # OPEN sent to the client
        b"\x63" + bytes(9),  # unknown frame type
        encode(Frame(FrameType.CONTROL, 0, b'{"op":"noop"}')),  # not a CONTROL message (P7)
        encode(Frame(FrameType.CONTROL, 0, b"not json")),
    ],
)
async def test_protocol_violations_drop_the_session(bad: bytes) -> None:
    h = await make(Role.CLIENT)
    h.peer.send_raw(bad)
    async with asyncio.timeout(2):
        await h.run
    assert h.session.closed
    h.peer.writer.close()


async def test_receive_counters_split_real_pad_and_dummy(client: Harness) -> None:
    stream, br, _bw = await open_attached(client)
    client.peer.send(Frame(FrameType.PAD, 0, pad_len=500))
    client.peer.send(Frame(FrameType.DATA, stream.id, b"abc", pad_len=97))
    assert await br.readexactly(3) == b"abc"
    down = client.counters.down
    # OPEN_OK (10) + PAD (510) + DATA (10 + 3 + 97)
    assert down.frames == 3
    assert down.dummy == 510
    assert down.pad == 97
    assert down.real == 10 + 13
    assert down.wire == down.real + down.pad + down.dummy


async def test_exit_role_rejects_duplicate_stream_ids() -> None:
    async def on_open(stream: Stream, host: str, port: int) -> None:
        await asyncio.sleep(10)  # still "connecting" when the duplicate arrives

    h = await make(Role.EXIT, on_open=on_open)
    h.peer.send(Frame(FrameType.OPEN, 5, encode_open("x.example", 443)))
    h.peer.send(Frame(FrameType.OPEN, 5, encode_open("x.example", 443)))
    async with asyncio.timeout(2):
        await h.run  # the session ends on the protocol error...
    assert h.session.closed
    assert not h.session.streams  # ...and the pending stream was torn down with it
    h.peer.writer.close()
