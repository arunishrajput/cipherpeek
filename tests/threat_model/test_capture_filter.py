"""THREAT_MODEL §5.1 / §6 (integration): the observer captures exactly the tunnel connection on
tunnelnet, packet for packet, and nothing from the SOCKS hop or any other interface.

The reference is an independent dumpcap|tshark run in the client container with its own filter.
"""

import socket
import time
from types import ModuleType

import httpx
import pytest
from stackutil import (
    CFG,
    CLIENT_API,
    OBS,
    OBSERVER_API,
    ORIGIN,
    capture_tunnel,
    compose,
    observer_status,
    record_ws,
    socks_client,
    tunnel_iface,
    wait_observer_idle,
)

pytestmark = pytest.mark.integration
QUIET_S = 1.5  # silence before/after the traffic, so both captures see the same packets


def traffic(origin: ModuleType) -> None:
    with socks_client() as http:
        assert http.get(f"{ORIGIN}/page.html").status_code == 200
        for name in origin.ASSETS:
            assert http.get(f"{ORIGIN}/assets/{name}").status_code == 200
        assert len(http.get(f"{ORIGIN}/files/1m.bin").content) == origin.FILES["1m.bin"]


def test_observer_captures_on_the_tunnel_iface_only() -> None:
    status = observer_status()
    assert status["capturing"] is True
    assert status["iface"] == tunnel_iface()
    procs = compose("exec", "-T", "observer", "ps", "-eo", "args")
    capturers = [line for line in procs.splitlines() if line.startswith(("tcpdump", "dumpcap"))]
    assert len(capturers) == 1, procs
    argv = capturers[0].split()
    assert argv[0] == "tcpdump"
    assert argv[argv.index("-i") + 1] == tunnel_iface()
    assert argv.count("-i") == 1  # one interface, never "any"
    assert argv[argv.index("-s") + 1] == str(OBS.capture.snaplen)
    assert argv[argv.index("-w") + 1] == "-"  # to the pipe, never a file
    bpf = capturers[0].split(" -w - ", 1)[1]
    assert bpf == f"tcp and host {CFG.network.exit_ip} and port {CFG.exit.tunnel_port}"


def test_observer_events_equal_an_independent_tunnel_capture(origin: ModuleType) -> None:
    wait_observer_idle(QUIET_S)
    # Headers only and a big buffer, like the observer, so the reference itself drops nothing.
    with capture_tunnel(snaplen=OBS.capture.snaplen) as reference, record_ws() as ws:
        traffic(origin)
        wait_observer_idle(QUIET_S)
    assert reference.dropped == 0, "the reference capture dropped packets: comparison invalid"
    observed = ws.packets()
    expected = [(+1 if p.up else -1, p.tcp_len) for p in reference if p.tcp_len > 0]
    assert len(expected) > 100  # the traffic really happened
    assert [(d, n) for _, d, n in observed] == expected
    # Same kernel clock: per-packet times agree to well under a millisecond.
    ref_t = [p.t for p in reference if p.tcp_len > 0]
    assert max(abs(a - b) for a, b in zip([t for t, _, _ in observed], ref_t, strict=True)) < 1e-3
    assert observer_status()["capture"]["queue_drops"] == 0


def test_socks_hop_and_api_traffic_is_invisible() -> None:
    wait_observer_idle(QUIET_S)
    before = observer_status()["capture"]
    front_iface = compose("exec", "-T", "client", "sh", "-c", "ip -4 route show default").split()[4]
    assert front_iface != tunnel_iface()
    socks_port, control_port = CFG.client.socks_port, CFG.client.control_port
    with (
        capture_tunnel(
            iface=front_iface,
            bpf=f"tcp port {socks_port} or tcp port {control_port} or tcp port {OBS.service.port}",
        ) as other,
        record_ws() as ws,
    ):
        t0 = time.time()
        # SOCKS-hop bytes that never open a tunnel stream: a bogus greeting, rejected locally.
        for _ in range(20):
            with socket.create_connection(("127.0.0.1", socks_port), timeout=5) as s:
                s.sendall(b"\x04" + b"x" * 4000)
                s.settimeout(5)
                try:
                    while s.recv(65536):
                        pass
                except OSError:
                    pass
        # Operator APIs on the same container (frontnet), including the observer's own.
        for _ in range(50):
            httpx.get(f"{CLIENT_API}/status", timeout=5).raise_for_status()
            httpx.get(f"{OBSERVER_API}/status", timeout=5).raise_for_status()
        time.sleep(0.5)
    after = observer_status()["capture"]
    seen = [(round(t - t0, 3), d, n) for t, d, n in ws.packets()]
    assert seen == [], (
        f"tunnel packets during SOCKS-hop/API traffic (t since start, dir, len): {seen}"
    )
    assert sum(p.tcp_len for p in other) > 20 * 4000  # the other-iface traffic really happened
    for key in ("packets_out", "packets_in", "bytes_out", "bytes_in", "foreign", "unparsed"):
        assert after[key] == before[key], key
