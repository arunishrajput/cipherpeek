"""Summarise the raw spike_mtu.sh captures into results/spike/mtu_offload.json and README.md.

Usage: spike_mtu_report.py WORK_DIR OUT_DIR SERVER_PORT CONDITION [CONDITION ...]
Every number in the outputs is computed here from the captured lengths; nothing is typed in.
"""

import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

MAX_FRAME_LEN = 1514  # Ethernet MTU 1500 + 14-byte header
MAX_TCP_LEN = 1448  # MSS 1460 minus 12 bytes of TCP timestamp options
RUNS = ("b_to_a", "a_to_b")
ETHTOOL_KEYS = (
    "tcp-segmentation-offload",
    "generic-segmentation-offload",
    "generic-receive-offload",
    "scatter-gather",
    "tx-checksumming",
    "rx-gro-hw",
)


def stats(values: np.ndarray) -> dict[str, int | None]:
    if values.size == 0:
        return {"max": None, "p50": None, "p99": None}
    pct = np.percentile(values, [50, 99], method="inverted_cdf")
    return {"max": int(values.max()), "p50": int(pct[0]), "p99": int(pct[1])}


def load_capture(path: Path, server_port: int) -> dict[str, dict]:
    rows = [line.split(",") for line in path.read_text().splitlines() if line.count(",") == 2]
    arr = np.array([[int(f or 0), int(t or 0), int(p or 0)] for f, t, p in rows], dtype=np.int64)
    if arr.size == 0:
        arr = np.zeros((0, 3), dtype=np.int64)
    out = {}
    # Packets sent from the iperf3 server port come from a; everything else comes from b.
    for direction, mask in (
        ("a_to_b", arr[:, 2] == server_port),
        ("b_to_a", arr[:, 2] != server_port),
    ):
        frames, tcp = arr[mask, 0], arr[mask, 1]
        data = tcp[tcp > 0]
        out[direction] = {
            "packets": int(mask.sum()),
            "data_packets": int(data.size),
            "frame_len": stats(frames),
            "tcp_len": stats(data),
        }
    return out


def direction_passes(d: dict) -> bool:
    fmax, tmax = d["frame_len"]["max"], d["tcp_len"]["max"]
    return d["packets"] > 0 and fmax <= MAX_FRAME_LEN and (tmax is None or tmax <= MAX_TCP_LEN)


def parse_ethtool(path: Path) -> dict[str, str]:
    state = {}
    for line in path.read_text().splitlines():
        key, _, value = line.strip().partition(":")
        if key in ETHTOOL_KEYS:
            state[key] = value.strip()
    return state


def parse_tshark(path: Path) -> dict[str, int | None]:
    text = path.read_text()
    captured = re.search(r"(\d+) packets? captured", text)
    dropped = re.search(r"(\d+) packets? dropped", text)
    if captured is None:
        return {"captured": None, "dropped": None}
    # tshark prints the "dropped" line only when something was dropped.
    return {"captured": int(captured.group(1)), "dropped": int(dropped.group(1)) if dropped else 0}


def parse_iperf(path: Path) -> dict[str, float | int | None]:
    end = json.loads(path.read_text()).get("end", {})
    received = end.get("sum_received", {})
    sent = end.get("sum_sent", {})
    bps = received.get("bits_per_second")
    return {
        "received_gbit_per_s": round(bps / 1e9, 2) if bps else None,
        "retransmits": sent.get("retransmits"),
    }


def main() -> int:
    work, out_dir, server_port = Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3])
    conditions = sys.argv[4:]
    env = dict(line.split("=", 1) for line in (work / "env.txt").read_text().splitlines())

    result: dict = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "generated_by": "scripts/spike_mtu.sh",
        "environment": {
            "docker_engine": env["docker_engine"],
            "kernel": env["kernel"],
            "iface": env["iface"],
            "iface_mtu": {"a": int(env["mtu_a"]), "b": int(env["mtu_b"])},
            "iperf_seconds": int(env["iperf_seconds"]),
            "capture_point": f"container a, {env['iface']} (snaplen 96)",
        },
        "pass_condition": {"max_frame_len": MAX_FRAME_LEN, "max_tcp_len": MAX_TCP_LEN},
        "conditions": {},
    }

    for cond in conditions:
        runs = {}
        for run in RUNS:
            directions = load_capture(work / f"{cond}.{run}.csv", server_port)
            runs[run] = {
                "data_direction": run,
                "capture_side": "receiver" if run == "b_to_a" else "sender",
                "iperf": parse_iperf(work / f"{cond}.{run}.iperf.json"),
                "tshark": parse_tshark(work / f"{cond}.{run}.tshark.txt"),
                "directions": directions,
            }
        passed = all(direction_passes(d) for r in runs.values() for d in r["directions"].values())
        result["conditions"][cond] = {
            "ethtool": {c: parse_ethtool(work / f"{cond}.ethtool.{c}.txt") for c in ("a", "b")},
            "runs": runs,
            "pass": passed,
        }

    off = result["conditions"].get("offloads_off", {})
    result["verdict"] = "PASS" if off.get("pass") else "FAIL"

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "mtu_offload.json").write_text(json.dumps(result, indent=2) + "\n")
    (out_dir / "README.md").write_text(render_readme(result))
    print(f"verdict (offloads_off): {result['verdict']}")
    return 0 if result["verdict"] == "PASS" else 1


def render_readme(r: dict) -> str:
    env = r["environment"]
    lines = [
        "# Phase 0 spike: MTU and offloads on a Docker Desktop bridge",
        "",
        "Generated by `scripts/spike_mtu.sh` (do not edit by hand). Data: `mtu_offload.json`.",
        "",
        f"- Generated: {r['generated_at']}",
        f"- Docker engine {env['docker_engine']}, VM kernel `{env['kernel']}`",
        f"- Interface MTU: a={env['iface_mtu']['a']}, b={env['iface_mtu']['b']}; "
        f"capture point: {env['capture_point']}; iperf3 {env['iperf_seconds']} s per run",
        f"- Pass condition (offloads off): max frame.len <= {r['pass_condition']['max_frame_len']}"
        f" and max tcp.len <= {r['pass_condition']['max_tcp_len']} in both directions",
        f"- **Verdict: {r['verdict']}**",
        "",
        "| Condition | Run | Direction | Packets | Max frame.len | p99 frame.len "
        "| Max tcp.len | p50 tcp.len | Throughput (Gbit/s) |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for cond, c in r["conditions"].items():
        for run, rr in c["runs"].items():
            for direction, d in rr["directions"].items():
                lines.append(
                    f"| {cond} | {run} ({rr['capture_side']}) | {direction} | {d['packets']} "
                    f"| {d['frame_len']['max']} | {d['frame_len']['p99']} | {d['tcp_len']['max']} "
                    f"| {d['tcp_len']['p50']} | {rr['iperf']['received_gbit_per_s']} |"
                )
    lines += ["", "Offload state per condition (container a / b):", ""]
    for cond, c in r["conditions"].items():
        a, b = c["ethtool"]["a"], c["ethtool"]["b"]
        feats = ", ".join(f"{k}={a.get(k)}/{b.get(k)}" for k in ETHTOOL_KEYS)
        lines.append(f"- `{cond}` (pass: {c['pass']}): {feats}")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    sys.exit(main())
