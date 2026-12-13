"""Task 1.10: byte-exact transfers through the Docker stack (host -> SOCKS -> client -> tunnelnet ->
exit -> origin), parallel streams, and the one-connection rule."""

import asyncio
import hashlib
import logging
import re
import time
from types import ModuleType

import httpx
from stackutil import (
    ORIGIN,
    SOCKS_URL,
    client_status,
    exit_stats,
    socks_client,
    tunnel_connections,
)

log = logging.getLogger(__name__)
MIB = 1024 * 1024


def test_origin_files_download_byte_exact(origin: ModuleType) -> None:
    with socks_client() as http:
        for name, size in origin.FILES.items():
            if size > 10 * MIB:
                continue  # the 50 MB file has its own test
            body = http.get(f"{ORIGIN}/files/{name}").raise_for_status().content
            assert len(body) == size, name
            assert hashlib.sha256(body).hexdigest() == origin.sha256_of(name, size), name


def test_50mb_download_byte_exact(origin: ModuleType) -> None:
    name, size = "50m.bin", origin.FILES["50m.bin"]
    h, got = hashlib.sha256(), 0
    start = time.monotonic()
    with socks_client() as http, http.stream("GET", f"{ORIGIN}/files/{name}") as r:
        r.raise_for_status()
        for chunk in r.iter_bytes():
            h.update(chunk)
            got += len(chunk)
    elapsed = time.monotonic() - start
    log.info("50 MiB download took %.2f s (debug only, not a result)", elapsed)
    assert got == size
    assert h.hexdigest() == origin.sha256_of(name, size)


def test_10mb_upload_byte_exact() -> None:
    body = hashlib.shake_256(b"upload").digest(10 * MIB)
    with socks_client() as http:
        reply = http.post(f"{ORIGIN}/sha256", content=body).raise_for_status().text
    assert reply == hashlib.sha256(body).hexdigest()


def test_page_with_20_parallel_subresources(origin: ModuleType) -> None:
    before = client_status()["streams"]["total"]

    async def run() -> list[bool]:
        limits = httpx.Limits(max_connections=20, max_keepalive_connections=20)
        async with httpx.AsyncClient(
            proxy=SOCKS_URL, verify=False, timeout=120, limits=limits
        ) as http:
            page = (await http.get(f"{ORIGIN}/page.html")).raise_for_status().text
            names = re.findall(r'src="/assets/([^"]+)"', page)
            assert sorted(names) == sorted(origin.ASSETS)
            responses = await asyncio.gather(*(http.get(f"{ORIGIN}/assets/{n}") for n in names))
            return [
                hashlib.sha256(r.content).hexdigest() == origin.sha256_of(n, origin.ASSETS[n])
                for n, r in zip(names, responses, strict=True)
            ]

    assert all(asyncio.run(run()))
    # 20 concurrent requests on HTTP/1.1 => 20 SOCKS streams...
    assert client_status()["streams"]["total"] - before >= 20
    # ...all multiplexed over the one tunnel connection.
    assert tunnel_connections() == 1
    assert exit_stats()["sessions"]["active"] == 1


def test_client_holds_exactly_one_tunnel_connection() -> None:
    assert tunnel_connections() == 1
    assert exit_stats()["sessions"]["active"] == 1


def test_counters_grow_and_mode0_adds_nothing(origin: ModuleType) -> None:
    st = client_status()
    assert st["mode"] == 0 and st["synced"]
    before = st["counters"]
    with socks_client() as http:
        http.get(f"{ORIGIN}/files/1m.bin").raise_for_status()
    after = client_status()["counters"]
    assert after["down_real"] - before["down_real"] >= MIB
    assert after["up_frames"] > before["up_frames"]
    # Counters are cumulative since the client started, and other tests may have run Mode 1, so
    # compare this Mode 0 window only: no padding, no dummies, wire == real.
    delta = {k: after[k] - before[k] for k in after}
    for d in ("up", "down"):
        assert delta[f"{d}_wire"] == delta[f"{d}_real"]
        assert delta[f"{d}_pad"] == delta[f"{d}_dummy"] == 0
