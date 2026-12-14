"""Mode 1 and live mode switching through a real in-process tunnel (ARCHITECTURE §6.3–§6.4).
The Docker versions of these (tunnelnet, a 50 MB download) are in tests/integration/."""

# ruff: noqa: F811  (the loopback module's fixtures are imported, then used as test arguments)

import asyncio
import hashlib

import pytest
from test_tunnel_loopback import (  # noqa: F401
    Targets,
    Tunnel,
    certs,
    config,
    content,
    socks_open,
    start_tunnel,
    targets,
    tunnel,
    until,
)

from cipherpeek.tunnel.certs import CertPaths, server_context
from cipherpeek.tunnel.client import ModeError
from cipherpeek.tunnel.exit import ExitServer
from cipherpeek.tunnel.framing import Frame
from cipherpeek.tunnel.policies import build

BUCKETS = set(config().shaping.mode1.buckets)


def record_sizes(t: Tunnel) -> dict[str, list[int]]:
    """Wire size of every frame the client sends (up) and receives (down) from now on."""
    sizes: dict[str, list[int]] = {"up": [], "down": []}
    for name in ("up", "down"):
        d = getattr(t.client.counters, name)
        orig = d.add

        def add(frame: Frame, orig=orig, name=name) -> None:
            sizes[name].append(frame.wire_len)
            orig(frame)

        d.add = add  # type: ignore[method-assign]
    return sizes


async def download(t: Tunnel, targets: Targets, seed: str, size: int) -> bytes:
    reader, writer = await socks_open(t.socks_port, "127.0.0.1", targets.source)
    writer.write(f"{seed} {size}\n".encode())
    got = await reader.read(-1)
    writer.close()
    return got


async def test_mode1_transfers_are_byte_exact_with_bucket_sizes_only(
    tunnel: Tunnel, targets: Targets
) -> None:
    await tunnel.client.set_mode(1)
    sizes = record_sizes(tunnel)
    before = tunnel.client.counters.as_dict()
    size = 2 * 1024 * 1024
    async with asyncio.timeout(30):
        got = await download(tunnel, targets, "m1-down", size)
        assert hashlib.sha256(got).digest() == hashlib.sha256(content("m1-down", size)).digest()
        reader, writer = await socks_open(tunnel.socks_port, "127.0.0.1", targets.sink)
        data = content("m1-up", size)
        writer.write(data)
        writer.write_eof()
        digest, count = (await reader.readline()).decode().split()
        assert (digest, int(count)) == (hashlib.sha256(data).hexdigest(), size)
        writer.close()
    assert sizes["up"] and sizes["down"]
    assert set(sizes["up"]) <= BUCKETS and set(sizes["down"]) <= BUCKETS
    after = tunnel.client.counters.as_dict()
    for d in ("up", "down"):
        delta = {
            k: after[f"{d}_{k}"] - before[f"{d}_{k}"] for k in ("real", "wire", "pad", "dummy")
        }
        assert delta["pad"] > 0  # every frame was padded up to a bucket
        assert delta["wire"] == delta["real"] + delta["pad"] + delta["dummy"]
    assert after["up_delay_ms"] == after["down_delay_ms"] == 0.0  # Mode 1 holds nothing back


async def test_switching_modes_mid_download_keeps_every_byte(
    tunnel: Tunnel, targets: Targets
) -> None:
    size = 24 * 1024 * 1024
    async with asyncio.timeout(60):
        reader, writer = await socks_open(tunnel.socks_port, "127.0.0.1", targets.source)
        writer.write(f"switch {size}\n".encode())
        h, got, switches, mode = hashlib.sha256(), 0, 0, 0
        while chunk := await reader.read(65536):
            h.update(chunk)
            got += len(chunk)
            if got > (switches + 1) * size // 8 and switches < 6:
                mode = 1 - mode
                await tunnel.client.set_mode(mode)  # 0 -> 1 -> 0 -> ... while data flows
                switches += 1
        writer.close()
    assert switches == 6 and got == size
    assert h.digest() == hashlib.sha256(content("switch", size)).digest()
    assert tunnel.client.connects == 1 and tunnel.client.synced  # no reconnect


async def test_exit_refuses_a_mismatched_config_and_the_client_reverts(
    certs: CertPaths,
) -> None:
    cfg = config()
    t = await start_tunnel(cfg, certs)
    # An exit whose Mode 1 parameters differ (a stale image, say) must not silently half-defend.
    other = cfg.model_copy(
        update={
            "shaping": cfg.shaping.model_copy(
                update={"mode1": cfg.shaping.mode1.model_copy(update={"pad_rate_hz": 1.0})}
            )
        }
    )
    await t.exit.close()
    t.exit = ExitServer(
        other,
        server_context(certs.cert, certs.key),
        listen=("127.0.0.1", 0),
        policy_book=build(other, mode2=[]),
    )
    await t.exit.start()
    t.client.exit_addr = ("127.0.0.1", t.exit.port)
    try:
        await t.client.wait_connected(5)
        with pytest.raises(ModeError) as err:
            await t.client.set_mode(1)
        assert err.value.status == 409 and "config_mismatch" in err.value.detail
        assert t.client.mode == 0 and t.client.synced
    finally:
        await t.client.close()
        await t.exit.close()


async def test_the_mode_is_reapplied_after_a_reconnect(
    certs: CertPaths,
    targets: Targets,
) -> None:
    cfg = config()
    t = await start_tunnel(cfg, certs)
    port = t.exit.port
    try:
        await t.client.wait_connected(5)
        await t.client.set_mode(1)
        await t.exit.close()
        await until(lambda: not t.client.connected)
        assert t.client.mode == 1  # the client keeps its mode while disconnected
        t.exit = ExitServer(
            cfg,
            server_context(certs.cert, certs.key),
            listen=("127.0.0.1", port),
            policy_book=build(cfg, mode2=[]),
        )
        await t.exit.start()
        await t.client.wait_connected(5)
        await until(lambda: t.client.synced)
        assert t.exit.stats()["modes"] == [t.client.policy.mode_tag]
        got = await download(t, targets, "after", 100_000)
        assert got == content("after", 100_000)
    finally:
        await t.client.close()
        await t.exit.close()


async def test_cover_traffic_stops_when_the_tunnel_is_idle(certs: CertPaths) -> None:
    cfg = config()
    m1 = cfg.shaping.mode1.model_copy(update={"pad_rate_hz": 200.0, "active_window_ms": 300})
    cfg = cfg.model_copy(update={"shaping": cfg.shaping.model_copy(update={"mode1": m1})})
    t = await start_tunnel(cfg, certs)
    try:
        await t.client.wait_connected(5)
        await t.client.set_mode(1)
        await asyncio.sleep(0.4)
        quiet = t.client.counters.as_dict()
        await asyncio.sleep(0.5)
        assert t.client.counters.as_dict() == quiet  # idle: nothing at all on the wire
        # A real stream frame makes both ends active: each sends PAD in its own direction.
        server = await asyncio.start_server(lambda r, w: w.close(), "127.0.0.1", 0)
        _, writer = await socks_open(t.socks_port, "127.0.0.1", server.sockets[0].getsockname()[1])
        writer.close()
        await asyncio.sleep(0.25)
        c = t.client.counters.as_dict()
        assert c["up_dummy"] > quiet["up_dummy"] and c["down_dummy"] > quiet["down_dummy"]
        await asyncio.sleep(0.5)
        settled = t.client.counters.as_dict()
        await asyncio.sleep(0.4)
        assert t.client.counters.as_dict() == settled  # and silent again after the window
        server.close()
    finally:
        await t.client.close()
        await t.exit.close()
