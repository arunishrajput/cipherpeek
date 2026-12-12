"""Helpers for integration tests: talk to the Docker stack (`make test-int` starts it)."""

import contextlib
import subprocess
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import httpx

from cipherpeek.common.paths import repo_root
from cipherpeek.tunnel.config import load_tunnel_config

CFG = load_tunnel_config()
COMPOSE = [
    "docker",
    "compose",
    "-f",
    str(repo_root() / "deploy" / "compose.yaml"),
    "--profile",
    "test",
]
CLIENT_API = f"http://127.0.0.1:{CFG.client.control_port}"
EXIT_API = f"http://127.0.0.1:{CFG.exit.stats_port}"
SOCKS_URL = f"socks5h://127.0.0.1:{CFG.client.socks_port}"  # socks5h: names resolve at the exit
ORIGIN = "https://origin"
EXIT_IP = str(CFG.network.exit_ip)
CLIENT_IP = str(CFG.network.client_ip)


def compose(*args: str, input: bytes | None = None, timeout: float = 120) -> str:
    out = subprocess.run(
        [*COMPOSE, *args], input=input, capture_output=True, timeout=timeout, check=False
    )
    if out.returncode != 0:
        raise AssertionError(f"docker compose {' '.join(args)} failed:\n{out.stderr.decode()}")
    return out.stdout.decode()


def in_client(script: str, timeout: float = 60) -> str:
    return compose("exec", "-T", "client", "sh", "-c", script, timeout=timeout)


def client_status() -> dict[str, Any]:
    return httpx.get(f"{CLIENT_API}/status", timeout=5).json()


def exit_stats() -> dict[str, Any]:
    return httpx.get(f"{EXIT_API}/stats", timeout=5).json()


def tunnel_connections() -> int:
    """Established TCP connections from the client container to the exit's tunnel port."""
    port = CFG.exit.tunnel_port
    out = in_client(f'ss -Htn state established "( dst {EXIT_IP} and dport = :{port} )"')
    return len([line for line in out.splitlines() if line.strip()])


def wait_for(predicate, timeout: float, what: str) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with contextlib.suppress(httpx.HTTPError, AssertionError):
            if predicate():
                return
        time.sleep(0.25)
    raise AssertionError(f"timed out after {timeout}s waiting for {what}")


def tunnel_up() -> bool:
    return httpx.get(f"{CLIENT_API}/health", timeout=3).status_code == 200


def socks_client(**kwargs: Any) -> httpx.Client:
    # The origin's cert is a throwaway self-signed one; integrity is checked via sha256 instead.
    return httpx.Client(proxy=SOCKS_URL, verify=False, timeout=120, **kwargs)


# --- capturing the observed link (test-only; the real observer arrives in Phase 2) ----------------


@dataclass
class Packet:
    up: bool  # client -> exit
    tcp_len: int
    records: list[int] = field(default_factory=list)  # TLS record lengths that end in this packet


@contextlib.contextmanager
def capture_tunnel() -> Iterator[list[Packet]]:
    """Capture the tunnelnet link inside the client container while the block runs.

    dumpcap streams pcapng into tshark over a pipe, so no capture file is ever written (ADR-003
    P0 note). Only the fields needed here leave the container, then the files are removed.
    """
    port = CFG.exit.tunnel_port
    iface = in_client(
        f"ip -4 route show to exact {CFG.network.tunnel_subnet} | awk '{{print $3}}'"
    ).strip()
    in_client("rm -f /tmp/tunnelcap.csv /tmp/tunnelcap.err")
    compose(
        "exec",
        "-d",
        "client",
        "sh",
        "-c",
        f"dumpcap -q -i {iface} -f 'tcp port {port}' -w - 2>/tmp/tunnelcap.err"
        f" | tshark -r - -l -n -d tcp.port=={port},tls -T fields -E separator=,"
        f" -E occurrence=a -E aggregator=';' -e ip.src -e tcp.len -e tls.record.length"
        f" >/tmp/tunnelcap.csv 2>>/tmp/tunnelcap.err",
    )
    wait_for(lambda: "Capturing on" in in_client("cat /tmp/tunnelcap.err"), 10, "dumpcap to start")
    packets: list[Packet] = []
    try:
        yield packets
    finally:
        time.sleep(0.3)  # let the last packets land
        in_client(
            "pkill -INT dumpcap; for i in $(seq 1 100); do pgrep -x tshark >/dev/null || break;"
            " sleep 0.1; done"
        )
        csv = in_client("cat /tmp/tunnelcap.csv; rm -f /tmp/tunnelcap.csv /tmp/tunnelcap.err")
        for line in csv.splitlines():
            src, tcp_len, records = (line.split(",") + ["", ""])[:3]
            if src not in (CLIENT_IP, EXIT_IP) or not tcp_len:
                continue
            packets.append(
                Packet(
                    up=src == CLIENT_IP,
                    tcp_len=int(tcp_len),
                    records=[int(r) for r in records.split(";") if r],
                )
            )
