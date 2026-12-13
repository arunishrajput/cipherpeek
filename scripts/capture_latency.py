"""Phase 2 evidence for ADR-003: capture-to-parse latency of dumpcap vs tcpdump --immediate-mode,
each piped into the same tshark field parser -> results/phase2/capture_latency.json.

Each tool runs briefly inside the observer container (same netns, iface, BPF and snaplen as the
observer, stopped by `timeout -s INT`, so the observer's own capture is untouched). A tiny reader
stamps every parsed line with the container's wall clock; lag = stamp - frame.time_epoch, both on
the same clock. Traffic goes to the test origin through the tunnel: spaced small requests (each
starts after a quiet second, the case that decides segment cutoffs), then one 10 MB download
(parser backlog under load).

Needs `make test-int`'s stack (client, exit, observer + the `test` origin). ~1 minute.

    uv run python scripts/capture_latency.py
"""

import datetime as dt
import json
import subprocess
import threading
import time
from typing import Any

import httpx
import numpy as np

from cipherpeek.capture.tshark import tshark_argv
from cipherpeek.common.paths import repo_root
from cipherpeek.observer.config import load_observer_config
from cipherpeek.tunnel.config import load_tunnel_config

TUNNEL = load_tunnel_config()
CAP = load_observer_config().capture
COMPOSE = [
    "docker",
    "compose",
    "-f",
    str(repo_root() / "deploy" / "compose.yaml"),
    "--profile",
    "test",
]
SOCKS = f"socks5h://127.0.0.1:{TUNNEL.client.socks_port}"
SMALL_REQUESTS = 10
SPACING_S = 1.0
RUN_S = 25  # each tool's capture runs this long (timeout -s INT)
STAMP = "import sys, time\nfor line in sys.stdin:\n    print(line.strip(), time.time(), flush=True)"


def capture_cmd(tool: str, iface: str) -> str:
    bpf = CAP.bpf
    if tool == "dumpcap":
        cap = f"dumpcap -q -i {iface} -s {CAP.snaplen} -B {CAP.kernel_buffer_mib} -f '{bpf}' -w -"
    else:
        cap = (
            f"tcpdump -i {iface} -s {CAP.snaplen} -B {CAP.kernel_buffer_mib * 1024} "
            f"--immediate-mode -U -n -w - '{bpf}'"
        )
    shark = " ".join(a if a != "separator=," else "'separator=,'" for a in tshark_argv())
    shark = shark.replace("-e ip.src -e tcp.len", "")  # only the capture time is needed here
    return f'timeout -s INT {RUN_S} {cap} 2>/dev/null | {shark} | python3 -c "{STAMP}"'


def dist(values: list[float]) -> dict[str, Any]:
    a = np.asarray(values, dtype=float)
    q = np.percentile(a, [50, 90, 99])
    return {
        "n": int(a.size),
        "p50": float(q[0]),
        "p90": float(q[1]),
        "p99": float(q[2]),
        "max": float(a.max()),
    }


def measure(tool: str, iface: str) -> dict[str, Any]:
    proc = subprocess.Popen(
        [*COMPOSE, "exec", "-T", "observer", "sh", "-c", capture_cmd(tool, iface)],
        stdout=subprocess.PIPE,
        text=True,
    )
    rows: list[tuple[float, float]] = []

    def read() -> None:
        assert proc.stdout
        for line in proc.stdout:
            parts = line.split()
            if len(parts) == 2:
                rows.append((float(parts[0]), float(parts[1])))

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    time.sleep(3)  # capture up
    phases: list[tuple[str, float, float]] = []
    with httpx.Client(proxy=SOCKS, verify=False, timeout=60) as http:
        t0 = time.time()
        for _ in range(SMALL_REQUESTS):
            time.sleep(SPACING_S)
            http.get("https://origin/health").raise_for_status()
        phases.append(("spaced_small_requests", t0, time.time()))
        time.sleep(SPACING_S)
        t1 = time.time()
        http.get("https://origin/files/10m.bin").raise_for_status()
        phases.append(("bulk_10mb_download", t1, time.time()))
    proc.wait(RUN_S + 30)
    reader.join(5)
    out: dict[str, Any] = {}
    for name, lo, hi in phases:
        lags = [stamp - t for t, stamp in rows if lo - 0.5 <= t <= hi + 0.5]
        out[name] = dist(lags)
    return out


def main() -> None:
    route = subprocess.run(
        [*COMPOSE, "exec", "-T", "observer", "cat", "/proc/net/route"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    from cipherpeek.capture.iface import iface_for_subnet

    iface = iface_for_subnet(CAP.tunnel_subnet, route)
    results = {tool: measure(tool, iface) for tool in ("dumpcap", "tcpdump")}
    git = ["git", "-C", str(repo_root())]
    sha = subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run([*git, "status", "--porcelain"], capture_output=True, text=True).stdout
    sha += "-dirty" if dirty.strip() else ""
    doc = {
        "experiment": "phase2-capture-latency",
        "label": "LIVE",
        "created_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "git_sha": sha,
        "what": "capture-to-parse lag (s) = container wall clock when tshark's line is read "
        "minus the packet's kernel capture time, per packet",
        "protocol": {
            "spaced_small_requests": f"{SMALL_REQUESTS} x GET /health, {SPACING_S}s apart",
            "bulk_10mb_download": "1 x GET /files/10m.bin via the tunnel",
            "snaplen": CAP.snaplen,
            "kernel_buffer_mib": CAP.kernel_buffer_mib,
            "parser": "tshark -r - -l -T fields -e frame.time_epoch (as the observer)",
        },
        "tools": results,
    }
    out = repo_root() / "results" / "phase2" / "capture_latency.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, indent=2) + "\n")
    print(json.dumps(results, indent=1))
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
