"""Tasks 7.5 + 9.3 integration: Modes 1 and 2 through the Docker stack (tunnelnet), and live mode
switching 0 ↔ 1 ↔ 2 during a 50 MB download without corruption or a reconnect (ARCHITECTURE
§6.3–§6.6).

Mode 2 sends nothing but cells: every TLS record is one 1426 B frame (record length field 1443)
and, since every record is exactly one MSS, every packet the observer sees is 1448 B.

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


MODE2_RECORD = CFG.network.max_shaped_frame + RECORD_FIELD_OVERHEAD
MODE2_PACKET = CFG.network.mss


def put_mode(mode: int, config_id: str | None = None) -> dict:
    body: dict = {"mode": mode} if config_id is None else {"mode": mode, "config_id": config_id}
    r = httpx.put(f"{CLIENT_API}/mode", json=body, timeout=10)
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


def test_switching_0_1_2_during_a_50mb_download_keeps_every_byte(origin: ModuleType) -> None:
    if 2 not in client_status()["supported_modes"]:
        pytest.skip("no Mode 2 books in artifacts/mode2 (run `cipherpeek mode2 build`)")
    name, size = "50m.bin", origin.FILES["50m.bin"]
    connects = client_status()["tunnel"]["connects"]
    h, got, switches = hashlib.sha256(), 0, []
    plan = [1, 2, 0, 2, 1, 0, 2, 0]
    try:
        # /slow/ (~3 MB/s) keeps the transfer going long enough for many switches.
        with socks_client() as http, http.stream("GET", f"{ORIGIN}/slow/{name}") as r:
            r.raise_for_status()
            for chunk in r.iter_bytes():
                h.update(chunk)
                got += len(chunk)
                if got > (len(switches) + 1) * size // 10 and len(switches) < len(plan):
                    mode = plan[len(switches)]
                    put_mode(mode)  # applied live, mid-stream, at both ends
                    switches.append(mode)
    finally:
        put_mode(0)
    log.info("switched %s during the download", switches)
    assert switches == plan
    assert got == size and h.hexdigest() == origin.sha256_of(name, size)
    st = client_status()
    assert st["tunnel"]["connects"] == connects  # no reconnect
    assert tunnel_connections() == 1 and exit_stats()["sessions"]["active"] == 1


@pytest.fixture
def mode2() -> Iterator[dict]:
    st = client_status()
    if 2 not in st["supported_modes"]:
        pytest.skip("no Mode 2 books in artifacts/mode2 (run `cipherpeek mode2 build`)")
    st = put_mode(2)
    try:
        yield st
    finally:
        put_mode(0)


def test_mode2_is_byte_exact_and_every_record_and_packet_is_a_cell(
    origin: ModuleType, mode2: dict
) -> None:
    assert mode2["mode_tag"] == f"m2-{mode2['config_id']}"
    assert exit_stats()["modes"] == [mode2["mode_tag"]]
    wait_observer_idle(CFG.shaping.mode2.new_load_ms / 1000 + 0.5)  # a fresh page load
    with capture_tunnel() as packets, record_ws() as rec, socks_client() as http:
        for name, size in origin.FILES.items():
            if size > 2 * MIB:
                continue
            body = http.get(f"{ORIGIN}/files/{name}").raise_for_status().content
            assert hashlib.sha256(body).hexdigest() == origin.sha256_of(name, size), name
        data = hashlib.shake_256(b"m2-upload").digest(MIB)
        assert http.post(f"{ORIGIN}/sha256", content=data).text == hashlib.sha256(data).hexdigest()
        st, ex = client_status(), exit_stats()
    assert packets.dropped == 0
    records = [r for p in packets for r in p.records]
    assert records and set(records) == {MODE2_RECORD}, sorted(set(records))[:10]
    lengths = [n for _, _, n in rec.packets()]
    assert lengths and set(lengths) == {MODE2_PACKET}, sorted(set(lengths))[:10]
    # the origin is not a site in the book: the load was routed by the trie, and both ends
    # play the same template of the same load
    cur, (exit_view,) = st["mode2"]["current"], ex["mode2"]
    assert cur["routed"] == "trie" and cur["load"] >= 1
    assert exit_view["current"]["load"] == cur["load"]
    assert exit_view["current"]["template"] == cur["template"]


def test_every_mode2_point_can_be_selected_live() -> None:
    st = client_status()
    points = [v for v in st["variants"] if v["mode"] == 2]
    if not points:
        pytest.skip("no Mode 2 books in artifacts/mode2 (run `cipherpeek mode2 build`)")
    try:
        for v in points:
            got = put_mode(2, v["config_id"])
            assert got["mode_tag"] == v["mode_tag"]
            assert exit_stats()["modes"] == [v["mode_tag"]]
        r = httpx.put(f"{CLIENT_API}/mode", json={"mode": 2, "config_id": "00000000"}, timeout=10)
        assert r.status_code == 409
    finally:
        put_mode(0)
