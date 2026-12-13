"""Task 7.5 integration: Mode 1 through the Docker stack (tunnelnet), and live mode switching
during a 50 MB download without corruption or a reconnect (ARCHITECTURE §6.3–§6.4).

What Mode 1 guarantees on the wire is that every TLS record carries one bucket-sized frame. A
record normally travels as one TCP segment, so packets show bucket sizes too, but a sender that is
congestion-window-limited (a bulk upload at full speed) can have the kernel pack queued records
into MSS-sized segments (ADR-016). So records are checked strictly here; the packet-size share on
real page loads is measured by task 7.6 (`results/phase7/mode1_size_hist.json`)."""

import hashlib
import logging
from collections.abc import Iterator
from types import ModuleType

import httpx
import pytest
from stackutil import (
    CFG,
    CLIENT_API,
    ORIGIN,
    capture_tunnel,
    client_status,
    exit_stats,
    record_ws,
    socks_client,
    tunnel_connections,
    wait_observer_idle,
)

log = logging.getLogger(__name__)
MIB = 1024 * 1024
# A frame of b bytes is a TLS record whose length field reads b + 17 (type byte + AEAD tag), and
# b + 22 B of TCP payload when it travels alone (ARCHITECTURE §5).
BUCKETS = CFG.shaping.mode1.buckets
RECORD_FIELD_OVERHEAD = CFG.network.tls_record_overhead_bytes - 5
BUCKET_RECORDS = {b + RECORD_FIELD_OVERHEAD for b in BUCKETS}
BUCKET_PACKETS = {b + CFG.network.tls_record_overhead_bytes for b in BUCKETS}


def put_mode(mode: int) -> dict:
    r = httpx.put(f"{CLIENT_API}/mode", json={"mode": mode}, timeout=10)
    assert r.status_code == 200, r.text
    st = r.json()
    assert st["mode_client"] == st["mode_exit"] == mode and st["synced"]
    return st


@pytest.fixture
def mode1() -> Iterator[dict]:
    st = put_mode(1)
    try:
        yield st
    finally:
        put_mode(0)  # every other integration test expects Mode 0


def test_mode1_transfers_are_byte_exact_and_every_record_is_a_bucket(
    origin: ModuleType, mode1: dict
) -> None:
    assert mode1["mode_tag"] == f"m1-{mode1['config_id']}"
    assert exit_stats()["modes"] == [mode1["mode_tag"]]
    before = client_status()["counters"]
    wait_observer_idle(2.0)
    with capture_tunnel() as packets, record_ws() as rec, socks_client() as http:
        for name, size in origin.FILES.items():
            if size > 10 * MIB:
                continue
            body = http.get(f"{ORIGIN}/files/{name}").raise_for_status().content
            assert hashlib.sha256(body).hexdigest() == origin.sha256_of(name, size), name
        data = hashlib.shake_256(b"m1-upload").digest(4 * MIB)
        assert http.post(f"{ORIGIN}/sha256", content=data).text == hashlib.sha256(data).hexdigest()
    assert packets.dropped == 0
    records = [r for p in packets for r in p.records]
    assert records and set(records) <= BUCKET_RECORDS, sorted(set(records) - BUCKET_RECORDS)[:10]
    seen = [n for _, _, n in rec.packets()]
    on = sum(n in BUCKET_PACKETS for n in seen)
    log.info("observer packets on a bucket size: %d of %d (debug only)", on, len(seen))
    assert seen and max(seen) <= CFG.network.mss
    after = client_status()["counters"]
    for d in ("up", "down"):
        assert after[f"{d}_pad"] > before[f"{d}_pad"]  # padding in both directions
        assert after[f"{d}_wire"] - before[f"{d}_wire"] == sum(
            after[f"{d}_{k}"] - before[f"{d}_{k}"] for k in ("real", "pad", "dummy")
        )


def test_switching_0_1_0_during_a_50mb_download_keeps_every_byte(origin: ModuleType) -> None:
    name, size = "50m.bin", origin.FILES["50m.bin"]
    connects = client_status()["tunnel"]["connects"]
    h, got, switches = hashlib.sha256(), 0, []
    try:
        # /slow/ (~3 MB/s) keeps the transfer going long enough for many switches.
        with socks_client() as http, http.stream("GET", f"{ORIGIN}/slow/{name}") as r:
            r.raise_for_status()
            for chunk in r.iter_bytes():
                h.update(chunk)
                got += len(chunk)
                if got > (len(switches) + 1) * size // 10 and len(switches) < 8:
                    mode = 1 - (switches[-1] if switches else 0)
                    put_mode(mode)  # applied live, mid-stream, at both ends
                    switches.append(mode)
    finally:
        put_mode(0)
    log.info("switched %s during the download", switches)
    assert switches == [1, 0] * 4
    assert got == size and h.hexdigest() == origin.sha256_of(name, size)
    st = client_status()
    assert st["tunnel"]["connects"] == connects  # no reconnect
    assert tunnel_connections() == 1 and exit_stats()["sessions"]["active"] == 1


def test_mode2_is_refused_and_leaves_the_mode_alone() -> None:
    r = httpx.put(f"{CLIENT_API}/mode", json={"mode": 2}, timeout=10)
    assert r.status_code == 409
    st = client_status()
    assert st["mode"] == 0 and st["synced"]
