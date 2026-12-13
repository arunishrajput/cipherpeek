"""Helpers for integration tests: talk to the Docker stack (`make test-int` starts it)."""

import contextlib
import functools
import importlib.util
import json
import re
import subprocess
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from types import ModuleType
from typing import Any

import httpx
from websockets.sync.client import connect as ws_connect

from cipherpeek.common.paths import repo_root
from cipherpeek.observer.config import load_observer_config
from cipherpeek.tunnel.config import load_tunnel_config

CFG = load_tunnel_config()
OBS = load_observer_config()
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
OBSERVER_API = f"http://127.0.0.1:{OBS.service.port}"
OBSERVER_WS = f"ws://127.0.0.1:{OBS.service.port}/ws/events"
DATA_DIR = repo_root() / OBS.service.data_dir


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


@functools.cache
def origin_module() -> ModuleType:
    """tests/integration/origin/server.py, imported by path for FILES/ASSETS/content()."""
    path = repo_root() / "tests" / "integration" / "origin" / "server.py"
    spec = importlib.util.spec_from_file_location("cipherpeek_test_origin", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def require_stack() -> None:
    """Fail fast (with the fix) if `make test-int` didn't bring the stack up."""
    import pytest

    try:
        wait_for(tunnel_up, 30, "the client's tunnel (/health 200)")
        wait_for(observer_up, 30, "the observer (/health 200)")
        with socks_client() as http:
            assert http.get(f"{ORIGIN}/health").text == "ok"
    except (AssertionError, httpx.HTTPError) as exc:
        pytest.fail(f"Docker stack not ready ({exc}). Run `make test-int`, which starts it.")


def socks_client(**kwargs: Any) -> httpx.Client:
    # The origin's cert is a throwaway self-signed one; integrity is checked via sha256 instead.
    return httpx.Client(proxy=SOCKS_URL, verify=False, timeout=120, **kwargs)


# --- the observer ---------------------------------------------------------------------------------


def observer_up() -> bool:
    return httpx.get(f"{OBSERVER_API}/health", timeout=3).status_code == 200


def observer_status() -> dict[str, Any]:
    return httpx.get(f"{OBSERVER_API}/status", timeout=5).json()


def wait_observer_idle(min_idle_s: float, timeout: float = 60) -> None:
    """Wait until the tunnel has been silent (no payload packets) for `min_idle_s`.

    /idle counts from the last packet the observer has *parsed*; packets still in the capture pipe
    aren't in it yet. So the answer is trusted only if a second reading, one drain margin later,
    shows that no packet arrived in between.
    """
    drain = OBS.service.tick_lag_s

    def idle() -> float:
        return httpx.get(f"{OBSERVER_API}/idle", timeout=3).json()["idle_s"]

    def settled() -> bool:
        first = idle()
        if first < min_idle_s:
            return False
        time.sleep(drain)
        return idle() >= first + drain * 0.8

    wait_for(settled, timeout, f"the tunnel to be idle for {min_idle_s}s")


def arm(trace_id: str, rel_path: str, timeout_s: float = 60) -> dict[str, Any]:
    body = {"trace_id": trace_id, "rel_path": rel_path, "timeout_s": timeout_s}
    return httpx.post(f"{OBSERVER_API}/record/arm", json=body, timeout=5).raise_for_status().json()


def wait_record(trace_id: str, timeout: float = 90) -> dict[str, Any]:
    result: dict[str, Any] = {}

    def finished() -> bool:
        result.update(httpx.get(f"{OBSERVER_API}/record/{trace_id}", timeout=3).json())
        return result["state"] in ("done", "timeout", "error")

    wait_for(finished, timeout, f"recording {trace_id} to finish")
    return result


def observer_logs() -> str:
    return compose("logs", "--no-color", "observer")


class WsRecording:
    """Every raw message the observer WebSocket sent while the block ran."""

    def __init__(self) -> None:
        self.raw: list[str] = []

    def messages(self) -> list[dict[str, Any]]:
        return [json.loads(r) for r in self.raw]

    def packets(self) -> list[tuple[float, int, int]]:
        return [
            (t, d, n) for m in self.messages() if m["type"] == "packets" for t, d, n in m["events"]
        ]


@contextlib.contextmanager
def record_ws() -> Iterator[WsRecording]:
    rec = WsRecording()
    stop, ready = threading.Event(), threading.Event()
    errors: list[BaseException] = []

    def run() -> None:
        try:
            with ws_connect(OBSERVER_WS, max_size=None) as ws:
                rec.raw.append(str(ws.recv(timeout=10)))  # hello: we are subscribed now
                ready.set()
                while not stop.is_set():
                    with contextlib.suppress(TimeoutError):
                        rec.raw.append(str(ws.recv(timeout=0.2)))
        except BaseException as exc:  # surfaced in the test thread below
            errors.append(exc)
            ready.set()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    assert ready.wait(15), "observer WebSocket did not say hello"
    if errors:
        raise errors[0]
    try:
        yield rec
    finally:
        time.sleep(0.5)  # > ws_batch_interval_s + tick: the last batch reaches us
        stop.set()
        thread.join(5)
    if errors:
        raise errors[0]


# --- independent capture inside the client container (test-only, not the observer) ----------------


def tunnel_iface() -> str:
    return in_client(
        f"ip -4 route show to exact {CFG.network.tunnel_subnet} | awk '{{print $3}}'"
    ).strip()


@dataclass
class Packet:
    t: float
    up: bool  # client -> exit
    tcp_len: int
    records: list[int] = field(default_factory=list)  # TLS record lengths that end in this packet


class Capture(list[Packet]):
    """Captured packets, plus the kernel/dumpcap drop count dumpcap reported at the end."""

    dropped: int | None = None


@contextlib.contextmanager
def capture_tunnel(
    iface: str | None = None,
    bpf: str | None = None,
    snaplen: int | None = None,
    buffer_mib: int = 32,
) -> Iterator[Capture]:
    """Capture inside the client container while the block runs (default: the tunnelnet link,
    `tcp port <tunnel port>`, full packets so TLS record lengths can be read).

    dumpcap streams pcapng into tshark over a pipe, so no capture file is ever written (ADR-003
    P0 note). Only the fields needed here leave the container, then the files are removed.
    """
    port = CFG.exit.tunnel_port
    iface = iface or tunnel_iface()
    bpf = bpf or f"tcp port {port}"
    snap = f" -s {snaplen}" if snaplen else ""
    in_client("rm -f /tmp/tunnelcap.csv /tmp/tunnelcap.err")
    compose(
        "exec",
        "-d",
        "client",
        "sh",
        "-c",
        f"dumpcap -q -i {iface}{snap} -B {buffer_mib} -f '{bpf}' -w - 2>/tmp/tunnelcap.err"
        f" | tshark -r - -l -n -d tcp.port=={port},tls -T fields -E separator=,"
        f" -E occurrence=a -E aggregator=';' -e frame.time_epoch -e ip.src -e tcp.len"
        f" -e tls.record.length >/tmp/tunnelcap.csv 2>>/tmp/tunnelcap.err",
    )
    wait_for(lambda: "Capturing on" in in_client("cat /tmp/tunnelcap.err"), 10, "dumpcap to start")
    packets = Capture()
    try:
        yield packets
    finally:
        time.sleep(0.3)  # let the last packets land
        in_client(
            "pkill -INT dumpcap; for i in $(seq 1 100); do pgrep -x tshark >/dev/null || break;"
            " sleep 0.1; done"
        )
        err = in_client("cat /tmp/tunnelcap.err")
        # "Packets received/dropped on interface 'eth1': 26/0 (pcap:0/dumpcap:0/...)"
        if m := re.search(r"received/dropped on interface '[^']+': \d+/(\d+)", err):
            packets.dropped = int(m.group(1))
        csv = in_client("cat /tmp/tunnelcap.csv; rm -f /tmp/tunnelcap.csv /tmp/tunnelcap.err")
        for line in csv.splitlines():
            t, src, tcp_len, records = (line.split(",") + ["", "", ""])[:4]
            if not tcp_len:
                continue
            packets.append(
                Packet(
                    t=float(t),
                    up=src == CLIENT_IP,
                    tcp_len=int(tcp_len),
                    records=[int(r) for r in records.split(";") if r],
                )
            )
