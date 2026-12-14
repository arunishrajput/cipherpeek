"""Mode 2 through a real in-process tunnel (task 9.3, ARCHITECTURE §6.6): byte-exact transfers sent
only as one-cell records, the exit following the client's template, the delay budget, many
streams, the trie fallback, and live switching 0 ↔ 1 ↔ 2 during a download. The Docker versions
(tunnelnet) are in tests/integration/test_mode_switching.py."""

# ruff: noqa: F811  (the loopback module's fixtures are imported, then used as test arguments)

import asyncio
import hashlib

import pytest
from morph_fakes import toy_mode2
from test_tunnel_loopback import (  # noqa: F401
    Targets,
    Tunnel,
    certs,
    config,
    content,
    socks_open,
    start_tunnel,
    targets,
    until,
)

from cipherpeek.tunnel.certs import CertPaths
from cipherpeek.tunnel.framing import Frame
from cipherpeek.tunnel.policies import build
from cipherpeek.tunnel.session import Session

CELL = 1426
NEW_LOAD_MS = 300


def mode2_config():
    cfg = config()
    return cfg.model_copy(  # the real window: Mode 2 holds data up to D, so credit matters
        update={"flow": cfg.flow.model_copy(update={"initial_window_bytes": 512 * 1024})}
    )


@pytest.fixture
async def m2(certs: CertPaths, monkeypatch: pytest.MonkeyPatch):
    """A tunnel whose both ends know the toy Mode 2 point; records every write by kind."""
    writes: dict[str, list[int]] = {"cell": [], "frame": []}
    orig_cell, orig_frame = Session._write_cell, Session._write_frame

    def write_cell(self: Session, frames: tuple[Frame, ...]) -> None:
        writes["cell"].append(sum(f.wire_len for f in frames))
        orig_cell(self, frames)

    def write_frame(self: Session, frame: Frame) -> None:
        writes["frame"].append(frame.wire_len)
        orig_frame(self, frame)

    monkeypatch.setattr(Session, "_write_cell", write_cell)
    monkeypatch.setattr(Session, "_write_frame", write_frame)
    cfg = mode2_config()
    pol = toy_mode2(hosts={"127.0.0.1": "tiny"}, new_load_ms=NEW_LOAD_MS)
    t = await start_tunnel(cfg, certs, book=build(cfg, mode2=[pol]))
    await t.client.wait_connected(5)
    t.writes = writes  # type: ignore[attr-defined]
    t.pol = pol  # type: ignore[attr-defined]
    yield t
    await t.client.close()
    await t.exit.close()


async def download(t: Tunnel, targets: Targets, seed: str, size: int, host="127.0.0.1") -> bytes:
    reader, writer = await socks_open(t.socks_port, host, targets.source)
    writer.write(f"{seed} {size}\n".encode())
    got = await reader.read(-1)
    writer.close()
    return got


async def quiet() -> None:
    await asyncio.sleep(NEW_LOAD_MS / 1000 + 0.15)


async def test_mode2_is_byte_exact_and_sends_only_cells(m2: Tunnel, targets: Targets) -> None:
    await m2.client.set_mode(2)
    assert m2.client.synced and m2.exit.stats()["modes"] == [m2.pol.mode_tag]
    await quiet()
    m2.writes["frame"].clear()
    m2.writes["cell"].clear()
    before = m2.client.counters.as_dict()
    size = 1_000_000
    assert await download(m2, targets, "m2", size) == content("m2", size)
    up = b"u" * 300_000
    reader, writer = await socks_open(m2.socks_port, "127.0.0.1", targets.sink)
    writer.write(up)
    writer.write_eof()
    reply = (await reader.read(-1)).decode().split()
    writer.close()
    assert reply == [hashlib.sha256(up).hexdigest(), str(len(up))]
    await until(lambda: m2.client.status()["mode2"]["current"]["tail_on"] is False, 10)
    after = m2.client.counters.as_dict()
    assert m2.writes["frame"] == []  # nothing bypasses the cells in Mode 2
    assert m2.writes["cell"] and set(m2.writes["cell"]) == {CELL}
    for d in ("up", "down"):
        assert (after[f"{d}_wire"] - before[f"{d}_wire"]) % CELL == 0
        assert after[f"{d}_wire"] > before[f"{d}_wire"]


async def test_the_exit_follows_the_template_within_the_delay_budget(
    m2: Tunnel, targets: Targets
) -> None:
    await m2.client.set_mode(2)
    await quiet()
    assert await download(m2, targets, "small", 20_000) == content("small", 20_000)
    cur = m2.client.status()["mode2"]["current"]
    assert cur["routed"] == "destination" and cur["load"] >= 1
    assert m2.pol.book.template_set[cur["template"]] == m2.pol.site_set["tiny"]
    (exit_view,) = m2.exit.stats()["mode2"]
    assert exit_view["current"]["template"] == cur["template"]
    assert exit_view["current"]["load"] == cur["load"]
    budget_ms = m2.pol.book.params.delay_ms
    timer_slack_ms = 60  # the event loop may wake late; the budget holds at the slot starts
    assert 0 < cur["max_delay_ms"] <= budget_ms + timer_slack_ms
    c = m2.client.counters.as_dict()
    assert c["up_held"] > 0 and c["up_delay_ms"] > 0


async def test_many_parallel_streams_in_mode2(m2: Tunnel, targets: Targets) -> None:
    await m2.client.set_mode(2)
    await quiet()

    async def fetch(i: int) -> bool:
        return await download(m2, targets, f"p{i}", 30_000 + i) == content(f"p{i}", 30_000 + i)

    assert all(await asyncio.gather(*(fetch(i) for i in range(20))))


async def test_unknown_hosts_are_routed_by_the_trie(m2: Tunnel, targets: Targets) -> None:
    await m2.client.set_mode(2)
    await quiet()
    assert await download(m2, targets, "trie", 50_000, host="localhost") == content("trie", 50_000)
    await until(lambda: not m2.client.status()["mode2"]["current"]["awaiting"])  # decide_ms
    cur = m2.client.status()["mode2"]["current"]
    assert cur["routed"] == "trie" and cur["template"] in m2.pol.book.templates
    (exit_view,) = m2.exit.stats()["mode2"]
    assert exit_view["current"]["template"] == cur["template"]


async def test_switching_0_1_2_during_a_download_is_lossless(m2: Tunnel, targets: Targets) -> None:
    size = 8 * 1024 * 1024
    task = asyncio.create_task(download(m2, targets, "switch", size))
    for mode in (1, 2, 0, 2, 1, 2, 0):
        await asyncio.sleep(0.15)
        await m2.client.set_mode(mode)
        assert m2.client.synced
    got = await asyncio.wait_for(task, 60)
    assert got == content("switch", size)
    assert m2.client.connects == 1


async def test_mode2_is_refused_by_an_exit_without_the_point(
    certs: CertPaths, targets: Targets
) -> None:
    cfg = mode2_config()
    pol = toy_mode2()
    t = await start_tunnel(cfg, certs, book=build(cfg, mode2=[pol]))
    try:
        await t.client.wait_connected(5)
        t.exit.policies = build(cfg, mode2=[toy_mode2(point="other")])
        from cipherpeek.tunnel.client import ModeError

        with pytest.raises(ModeError) as err:
            await t.client.set_mode(2)
        assert err.value.status == 409 and "config_mismatch" in err.value.detail
        assert t.client.mode == 0
        assert await download(t, targets, "after", 10_000) == content("after", 10_000)
    finally:
        await t.client.close()
        await t.exit.close()


def test_the_real_points_route_every_monitored_site_to_its_set() -> None:
    """With the books from `cipherpeek mode2 build`: each monitored site's landing host maps to
    its own set, and no other site maps to a set (they are routed by the trie)."""
    from urllib.parse import urlsplit

    from cipherpeek.common.config import load_yaml
    from cipherpeek.tunnel.config import load_tunnel_config
    from cipherpeek.tunnel.policies.mode2 import load_policies

    pols = load_policies(load_tunnel_config(), on_missing=lambda msg: None)
    if not pols:
        pytest.skip("no Mode 2 books in artifacts/mode2 (run `cipherpeek mode2 build`)")
    sites = load_yaml("sites")["sites"]
    for pol in pols:
        for s in sites:
            got = pol.set_for_host(urlsplit(s["url"]).hostname)
            want = pol.site_set[s["id"]] if s["kind"] == "monitored" else None
            assert got == want, (pol.point, s["id"])


async def test_mode2_is_reapplied_after_a_reconnect(certs: CertPaths, targets: Targets) -> None:
    from cipherpeek.tunnel.certs import server_context
    from cipherpeek.tunnel.exit import ExitServer

    cfg = mode2_config()
    pol = toy_mode2(new_load_ms=NEW_LOAD_MS)
    book = build(cfg, mode2=[pol])
    t = await start_tunnel(cfg, certs, book=book)
    port = t.exit.port
    try:
        await t.client.wait_connected(5)
        await t.client.set_mode(2)
        await t.exit.close()
        await until(lambda: not t.client.connected)
        t.exit = ExitServer(
            cfg, server_context(certs.cert, certs.key), listen=("127.0.0.1", port), policy_book=book
        )
        await t.exit.start()
        await t.client.wait_connected(5)
        await until(lambda: t.client.synced)
        assert t.exit.stats()["modes"] == [pol.mode_tag]
        await quiet()
        assert await download(t, targets, "again", 40_000) == content("again", 40_000)
        assert t.client.status()["mode2"]["current"]["routed"] == "destination"
    finally:
        await t.client.close()
        await t.exit.close()
