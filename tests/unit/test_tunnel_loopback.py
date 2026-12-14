"""In-process tunnel tests: a real ExitServer and TunnelClient talking TLS 1.3 over 127.0.0.1,
with local target servers. No Docker or internet; the Docker stack is covered by
tests/integration/."""

import asyncio
import hashlib
import socket
import struct
from collections.abc import AsyncIterator
from dataclasses import dataclass
from ipaddress import IPv4Address
from pathlib import Path

import httpx
import pytest

from cipherpeek.tunnel.certs import (
    CertPaths,
    client_context,
    generate_exit_cert,
    read_fingerprint,
    server_context,
)
from cipherpeek.tunnel.client import TunnelClient
from cipherpeek.tunnel.config import TunnelConfig, load_tunnel_config
from cipherpeek.tunnel.control_api import create_client_app, create_exit_app
from cipherpeek.tunnel.exit import ExitServer
from cipherpeek.tunnel.policies import PolicyBook, build
from cipherpeek.tunnel.socks5 import Reply

SMALL_WINDOW = 64 * 1024  # so multi-MB transfers need many WINDOW round trips


def content(seed: str, size: int) -> bytes:
    return hashlib.shake_256(seed.encode()).digest(size)


def config(**client_overrides: float) -> TunnelConfig:
    cfg = load_tunnel_config()
    return cfg.model_copy(
        update={
            "flow": cfg.flow.model_copy(update={"initial_window_bytes": SMALL_WINDOW}),
            "client": cfg.client.model_copy(
                update={"reconnect_initial_s": 0.05, "reconnect_max_s": 0.2, **client_overrides}
            ),
        }
    )


# --- local target servers ------------------------------------------------------------------------


@dataclass
class Targets:
    echo: int  # echoes bytes; half-closes after the peer's EOF
    source: int  # reads "<seed> <size>\n", sends content(seed, size), closes
    sink: int  # reads to EOF, replies "<sha256> <count>\n", closes
    sent: dict[str, int]  # source progress per seed, to observe backpressure


async def _echo(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    while data := await reader.read(65536):
        writer.write(data)
        await writer.drain()
    writer.write_eof()
    writer.close()


def _make_source(sent: dict[str, int]):
    async def source(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        seed, size = (await reader.readline()).decode().split()
        data = content(seed, int(size))
        sent[seed] = 0
        try:
            for i in range(0, len(data), 65536):
                writer.write(data[i : i + 65536])
                await writer.drain()
                sent[seed] = i + len(data[i : i + 65536])
        except ConnectionError:
            pass  # the exit tore the connection down (abort tests): expected, like a real site
        writer.close()

    return source


async def _sink(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    h, n = hashlib.sha256(), 0
    while data := await reader.read(65536):
        h.update(data)
        n += len(data)
    writer.write(f"{h.hexdigest()} {n}\n".encode())
    await writer.drain()
    writer.close()


@pytest.fixture
async def targets() -> AsyncIterator[Targets]:
    sent: dict[str, int] = {}
    servers = [
        await asyncio.start_server(cb, "127.0.0.1", 0) for cb in (_echo, _make_source(sent), _sink)
    ]
    ports = [s.sockets[0].getsockname()[1] for s in servers]
    yield Targets(*ports, sent=sent)
    for s in servers:
        s.close()


# --- the tunnel under test -----------------------------------------------------------------------


@dataclass
class Tunnel:
    cfg: TunnelConfig
    certs: CertPaths
    exit: ExitServer
    client: TunnelClient

    @property
    def socks_port(self) -> int:
        return self.client.socks_port


@pytest.fixture
def certs(tmp_path: Path) -> CertPaths:
    return generate_exit_cert(tmp_path / "certs", "cipherpeek-exit", IPv4Address("10.77.0.20"), 30)


async def start_tunnel(
    cfg: TunnelConfig, certs: CertPaths, pin: str | None = None, book: PolicyBook | None = None
) -> Tunnel:
    """Both ends get the same policy book: by default Modes 0 and 1 only, so unit tests never
    depend on the Mode 2 books in artifacts/ (Mode 2 tests pass a toy book)."""
    book = book if book is not None else build(cfg, mode2=[])
    exit_server = ExitServer(
        cfg, server_context(certs.cert, certs.key), listen=("127.0.0.1", 0), policy_book=book
    )
    await exit_server.start()
    client = TunnelClient(
        cfg,
        client_context(certs.cert),
        pin or read_fingerprint(certs.fingerprint),
        exit_addr=("127.0.0.1", exit_server.port),
        socks_listen=("127.0.0.1", 0),
        policy_book=book,
    )
    await client.start()
    return Tunnel(cfg, certs, exit_server, client)


@pytest.fixture
async def tunnel(certs: CertPaths) -> AsyncIterator[Tunnel]:
    t = await start_tunnel(config(), certs)
    await t.client.wait_connected(5)
    yield t
    await t.client.close()
    await t.exit.close()


# --- a tiny SOCKS5 client ---------------------------------------------------------------------


class SocksRefused(Exception):
    def __init__(self, code: int) -> None:
        super().__init__(f"SOCKS reply {code}")
        self.code = code


async def socks_open(
    socks_port: int, host: str, port: int, *, atyp: int | None = None, cmd: int = 1
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    reader, writer = await asyncio.open_connection("127.0.0.1", socks_port)
    writer.write(b"\x05\x01\x00")
    assert await reader.readexactly(2) == b"\x05\x00"
    if atyp == 1:
        addr = b"\x01" + socket.inet_pton(socket.AF_INET, host)
    elif atyp == 4:
        addr = b"\x04" + socket.inet_pton(socket.AF_INET6, host)
    else:
        addr = b"\x03" + bytes([len(host)]) + host.encode()
    writer.write(bytes([5, cmd, 0]) + addr + struct.pack("!H", port))
    rep = await reader.readexactly(10)
    if rep[1] != 0:
        writer.close()
        raise SocksRefused(rep[1])
    return reader, writer


async def until(predicate, timeout: float = 5.0) -> None:
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.02)


# --- tests ------------------------------------------------------------------------------------


@pytest.mark.parametrize(("host", "atyp"), [("localhost", None), ("127.0.0.1", 1)])
async def test_echo_round_trip(tunnel: Tunnel, targets: Targets, host: str, atyp: int) -> None:
    async with asyncio.timeout(10):
        reader, writer = await socks_open(tunnel.socks_port, host, targets.echo, atyp=atyp)
        writer.write(b"hello through the tunnel")
        assert await reader.readexactly(24) == b"hello through the tunnel"
        writer.close()


async def test_ipv6_address_type(certs: CertPaths) -> None:
    try:
        server = await asyncio.start_server(_echo, "::1", 0)
    except OSError:
        pytest.skip("no IPv6 loopback")
    port = server.sockets[0].getsockname()[1]
    t = await start_tunnel(config(), certs)
    try:
        await t.client.wait_connected(5)
        async with asyncio.timeout(10):
            reader, writer = await socks_open(t.socks_port, "::1", port, atyp=4)
            writer.write(b"v6")
            assert await reader.readexactly(2) == b"v6"
            writer.close()
    finally:
        await t.client.close()
        await t.exit.close()
        server.close()


async def test_large_transfers_both_ways_are_byte_exact(tunnel: Tunnel, targets: Targets) -> None:
    size = 3 * 1024 * 1024  # 48x the window: needs many WINDOW credits
    async with asyncio.timeout(30):
        reader, writer = await socks_open(tunnel.socks_port, "127.0.0.1", targets.source)
        writer.write(f"down {size}\n".encode())
        got = await reader.read(-1)
        assert hashlib.sha256(got).digest() == hashlib.sha256(content("down", size)).digest()
        writer.close()

        reader, writer = await socks_open(tunnel.socks_port, "127.0.0.1", targets.sink)
        data = content("up", size)
        writer.write(data)
        writer.write_eof()
        digest, count = (await reader.readline()).decode().split()
        assert (digest, int(count)) == (hashlib.sha256(data).hexdigest(), size)
        writer.close()
    assert tunnel.exit.stats()["counters"]["up_frames"] > size // SMALL_WINDOW  # WINDOWs flowed


async def test_half_close_delivers_everything(tunnel: Tunnel, targets: Targets) -> None:
    async with asyncio.timeout(10):
        reader, writer = await socks_open(tunnel.socks_port, "127.0.0.1", targets.echo)
        writer.write(b"x" * 100_000)
        writer.write_eof()  # our half-close travels as DATA+FIN; the echo half-closes back
        assert await reader.read(-1) == b"x" * 100_000
        writer.close()


async def test_twenty_parallel_streams_share_one_tunnel(tunnel: Tunnel, targets: Targets) -> None:
    async def fetch(i: int) -> bool:
        reader, writer = await socks_open(tunnel.socks_port, "127.0.0.1", targets.source)
        writer.write(f"p{i} {200_000 + i}\n".encode())
        got = await reader.read(-1)
        writer.close()
        return got == content(f"p{i}", 200_000 + i)

    async with asyncio.timeout(30):
        assert all(await asyncio.gather(*(fetch(i) for i in range(20))))
    assert tunnel.exit.sessions_total == 1
    assert tunnel.client.connects == 1
    assert tunnel.exit.stats()["streams"]["opens_ok"] == 20


async def test_stalled_stream_does_not_block_others(tunnel: Tunnel, targets: Targets) -> None:
    big = 64 * 1024 * 1024
    async with asyncio.timeout(20):
        _stalled_r, stalled_w = await socks_open(tunnel.socks_port, "127.0.0.1", targets.source)
        stalled_w.write(f"stall {big}\n".encode())  # ...and never read the reply
        await until(lambda: targets.sent.get("stall", 0) > 0)
        await asyncio.sleep(0.5)
        for _ in range(5):  # another stream still round-trips while the first is stalled
            reader, writer = await socks_open(tunnel.socks_port, "127.0.0.1", targets.echo)
            writer.write(b"ping")
            assert await reader.readexactly(4) == b"ping"
            writer.close()
        # Backpressure reached the origin: it could not push the whole object.
        assert targets.sent["stall"] < big
        stalled_w.close()


async def test_client_abort_mid_stream_frees_both_ends(tunnel: Tunnel, targets: Targets) -> None:
    async with asyncio.timeout(10):
        reader, writer = await socks_open(tunnel.socks_port, "127.0.0.1", targets.source)
        writer.write(f"abort {32 * 1024 * 1024}\n".encode())
        await reader.readexactly(100_000)
        writer.transport.abort()  # the browser vanishes mid-download
        await until(lambda: tunnel.client.status()["streams"]["active"] == 0)
        await until(lambda: tunnel.exit.stats()["streams"]["active"] == 0)
        # ...and the tunnel keeps working.
        reader, writer = await socks_open(tunnel.socks_port, "127.0.0.1", targets.echo)
        writer.write(b"still ok")
        assert await reader.readexactly(8) == b"still ok"
        writer.close()


@pytest.mark.parametrize(
    ("request_bytes", "code"),
    [
        (b"\x05\x02\x00\x01\x7f\x00\x00\x01\x00\x50", Reply.COMMAND_NOT_SUPPORTED),  # BIND
        (b"\x05\x03\x00\x01\x7f\x00\x00\x01\x00\x50", Reply.COMMAND_NOT_SUPPORTED),  # UDP
        (b"\x05\x01\x00\x09", Reply.ADDRESS_TYPE_NOT_SUPPORTED),
    ],
)
async def test_unsupported_requests_get_the_right_reply(
    tunnel: Tunnel, request_bytes: bytes, code: int
) -> None:
    async with asyncio.timeout(5):
        reader, writer = await asyncio.open_connection("127.0.0.1", tunnel.socks_port)
        writer.write(b"\x05\x01\x00")
        assert await reader.readexactly(2) == b"\x05\x00"
        writer.write(request_bytes)
        rep = await reader.readexactly(10)
        assert rep[:2] == bytes([5, code])
        assert await reader.read() == b""  # and the connection is closed
        writer.close()


async def test_auth_required_is_refused(tunnel: Tunnel) -> None:
    async with asyncio.timeout(5):
        reader, writer = await asyncio.open_connection("127.0.0.1", tunnel.socks_port)
        writer.write(b"\x05\x01\x02")  # username/password only
        assert await reader.readexactly(2) == b"\x05\xff"
        writer.close()


async def test_connect_errors_map_to_socks_replies(tunnel: Tunnel) -> None:
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    closed_port = probe.getsockname()[1]
    probe.close()  # nothing listens here now
    async with asyncio.timeout(15):
        with pytest.raises(SocksRefused) as refused:
            await socks_open(tunnel.socks_port, "127.0.0.1", closed_port)
        assert refused.value.code == Reply.CONNECTION_REFUSED
        with pytest.raises(SocksRefused) as unknown:
            await socks_open(tunnel.socks_port, "no-such-host.invalid", 443)
        assert unknown.value.code == Reply.HOST_UNREACHABLE
    assert tunnel.exit.stats()["streams"]["opens_failed"] == 2


async def test_exit_restart_client_reconnects(certs: CertPaths, targets: Targets) -> None:
    cfg = config()
    t = await start_tunnel(cfg, certs)
    port = t.exit.port
    try:
        await t.client.wait_connected(5)
        reader, writer = await socks_open(t.socks_port, "127.0.0.1", targets.source)
        writer.write(f"inflight {64 * 1024 * 1024}\n".encode())
        await reader.readexactly(10_000)

        await t.exit.close()  # the exit goes away mid-download
        async with asyncio.timeout(5):
            while await reader.read(65536):  # the in-flight stream ends instead of hanging
                pass
        writer.close()
        await until(lambda: not t.client.connected)

        new_exit = ExitServer(
            cfg,
            server_context(certs.cert, certs.key),
            listen=("127.0.0.1", port),
            policy_book=build(cfg, mode2=[]),
        )
        await new_exit.start()
        t.exit = new_exit
        await t.client.wait_connected(5)
        assert t.client.connects == 2
        async with asyncio.timeout(5):
            reader, writer = await socks_open(t.socks_port, "127.0.0.1", targets.echo)
            writer.write(b"back")
            assert await reader.readexactly(4) == b"back"
            writer.close()
    finally:
        await t.client.close()
        await t.exit.close()


async def test_wrong_pin_never_connects(certs: CertPaths, targets: Targets) -> None:
    t = await start_tunnel(config(tunnel_wait_s=0.3), certs, pin="ab" * 32)
    try:
        await until(lambda: t.client.last_error is not None)
        assert "PinMismatchError" in t.client.last_error
        assert not t.client.connected
        assert t.exit.sessions_total == 0 or not t.exit.sessions
        with pytest.raises(SocksRefused) as refused:
            await socks_open(t.socks_port, "127.0.0.1", targets.echo)
        assert refused.value.code == Reply.GENERAL_FAILURE
    finally:
        await t.client.close()
        await t.exit.close()


async def test_mode0_counters_add_up(tunnel: Tunnel, targets: Targets) -> None:
    async with asyncio.timeout(10):
        reader, writer = await socks_open(tunnel.socks_port, "127.0.0.1", targets.source)
        writer.write(b"count 500000\n")
        assert len(await reader.read(-1)) == 500_000
        writer.close()
    await until(lambda: tunnel.exit.stats()["counters"]["down_frames"] >= 1)
    c = tunnel.client.counters.as_dict()
    assert c["down_real"] > 500_000  # payload + frame headers
    for d in ("up", "down"):
        # Mode 0 adds nothing: wire == real, so BO_live is 0 by construction (EXPERIMENTS §3.4).
        assert c[f"{d}_wire"] == c[f"{d}_real"]
        assert c[f"{d}_pad"] == c[f"{d}_dummy"] == 0
    await until(lambda: tunnel.exit.counters.as_dict()["down_wire"] == c["down_wire"])
    assert tunnel.exit.counters.as_dict()["down_wire"] == c["down_wire"]  # both ends agree


async def test_tunnel_socket_has_nodelay(tunnel: Tunnel) -> None:
    sock = tunnel.client.session._writer.get_extra_info("socket")
    assert sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY) != 0


async def test_control_api(tunnel: Tunnel) -> None:
    transport = httpx.ASGITransport(app=create_client_app(tunnel.client))
    async with httpx.AsyncClient(transport=transport, base_url="http://ctl") as api:
        health = await api.get("/health")
        assert health.status_code == 200 and health.json()["tunnel"] == "connected"
        status = (await api.get("/status")).json()
        assert status["mode"] == 0 and status["tunnel"]["state"] == "connected"
        assert status["supported_modes"] == [0, 1]  # the dashboard enables mode buttons from this
        assert status["synced"] and status["mode_exit"] == 0 and status["mode_tag"] == "m0"
        assert set((await api.get("/counters")).json()) == set(status["counters"])
        assert (await api.put("/mode", json={"mode": 0})).status_code == 200
        on = await api.put("/mode", json={"mode": 1})
        assert on.status_code == 200, on.text
        st = on.json()  # the PUT returns once the exit has acknowledged
        assert st["mode_client"] == st["mode_exit"] == 1 and st["synced"]
        assert st["mode_tag"] == f"m1-{st['config_id']}" and len(st["config_id"]) == 8
        assert (await api.put("/mode", json={"mode": 2})).status_code == 409  # P9
        assert (await api.put("/mode", json={"mode": 3})).status_code == 422
        assert (await api.get("/status")).json()["mode_tag"] == st["mode_tag"]  # 2 left it as is
    exit_transport = httpx.ASGITransport(app=create_exit_app(tunnel.exit))
    async with httpx.AsyncClient(transport=exit_transport, base_url="http://exit") as api:
        assert (await api.get("/health")).status_code == 200
        stats = (await api.get("/stats")).json()
        assert stats["sessions"]["active"] == 1
        assert stats["modes"] == [st["mode_tag"]] and stats["mode_switches"] == 2  # 0, then 1
    await tunnel.client.set_mode(0)
    assert tunnel.client.synced and tunnel.client.exit_mode == (0, None)


async def test_health_is_503_while_disconnected(certs: CertPaths) -> None:
    t = await start_tunnel(config(), certs, pin="cd" * 32)
    transport = httpx.ASGITransport(app=create_client_app(t.client))
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://ctl") as api:
            assert (await api.get("/health")).status_code == 503
    finally:
        await t.client.close()
        await t.exit.close()
