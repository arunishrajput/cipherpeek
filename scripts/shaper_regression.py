"""Task 7.1 evidence: Mode 0 is unchanged by the shaper refactor (ARCHITECTURE §6.3).

The same fixed workload runs through the Docker stack against the test origin, and the observer's
packet stream (what the attacker sees: direction + TCP payload length) is recorded:

    uv run python scripts/shaper_regression.py capture --label pre-a   # before the refactor
    uv run python scripts/shaper_regression.py capture --label pre-b   # run-to-run variation
    uv run python scripts/shaper_regression.py capture --label post    # after it (make up first)
    uv run python scripts/shaper_regression.py compare

Needs the stack + the test origin (`make test-int`, or `make up` and
`docker compose -f deploy/compose.yaml --profile test up -d --wait origin`).

Pass rule, fixed before the `post` capture: per direction, the two-sample Kolmogorov–Smirnov
distance between `post` and each `pre` run is at most max(KS_FLOOR, KS_FACTOR × KS(pre-a, pre-b)).
TCP segmentation varies run to run, so packet lengths are compared as distributions.
"""

import argparse
import asyncio
import datetime as dt
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

import httpx
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests" / "integration"))
from stackutil import (  # noqa: E402
    ORIGIN,
    SOCKS_URL,
    client_status,
    observer_up,
    record_ws,
    socks_client,
    tunnel_up,
    wait_for,
    wait_observer_idle,
)

from cipherpeek.common.paths import repo_root  # noqa: E402
from cipherpeek.common.provenance import git_sha  # noqa: E402

OUT = repo_root() / "results" / "phase7" / "mode0_regression"
REPEATS = 3
KS_FLOOR = 0.05
KS_FACTOR = 2.0
WORKLOAD = "test origin: (page + 20 parallel subresources, then a 1 MiB file) x 3"


async def _page() -> None:
    limits = httpx.Limits(max_connections=20, max_keepalive_connections=20)
    async with httpx.AsyncClient(proxy=SOCKS_URL, verify=False, timeout=120, limits=limits) as h:
        page = (await h.get(f"{ORIGIN}/page.html")).raise_for_status().text
        names = re.findall(r'src="/assets/([^"]+)"', page)
        await asyncio.gather(*(h.get(f"{ORIGIN}/assets/{n}") for n in names))
        (await h.get(f"{ORIGIN}/files/1m.bin")).raise_for_status()


def _require_stack() -> None:
    wait_for(tunnel_up, 30, "the client's tunnel (/health 200)")
    wait_for(observer_up, 30, "the observer (/health 200)")
    with socks_client() as http:
        if http.get(f"{ORIGIN}/health").text != "ok":
            raise SystemExit("the test origin is not reachable through the tunnel")


def capture(label: str) -> Path:
    _require_stack()
    mode = client_status()["mode"]
    if mode != 0:
        raise SystemExit(f"the tunnel is in mode {mode}; this check is about Mode 0")
    wait_observer_idle(2.0)
    with record_ws() as rec:
        for _ in range(REPEATS):
            asyncio.run(_page())
            time.sleep(0.5)
    pkts = rec.packets()
    hist = {
        name: dict(sorted(Counter(n for _, d, n in pkts if d == sign).items()))
        for name, sign in (("up", 1), ("down", -1))
    }
    doc = {
        "label": label,
        "created_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "git_sha": git_sha(),
        "workload": WORKLOAD,
        "packets": {k: sum(v.values()) for k, v in hist.items()},
        "length_counts": {k: {str(n): c for n, c in v.items()} for k, v in hist.items()},
    }
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{label}.json"
    path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    print(f"{label}: up {doc['packets']['up']} packets, down {doc['packets']['down']} -> {path}")
    return path


def _expand(counts: dict[str, int]) -> np.ndarray:
    return np.repeat(np.array([int(k) for k in counts], dtype=np.int64), list(counts.values()))


def ks(a: np.ndarray, b: np.ndarray) -> float:
    """Two-sample Kolmogorov–Smirnov distance (sup |F_a − F_b|) on integer lengths."""
    grid = np.union1d(a, b)
    fa = np.searchsorted(np.sort(a), grid, side="right") / len(a)
    fb = np.searchsorted(np.sort(b), grid, side="right") / len(b)
    return float(np.max(np.abs(fa - fb)))


def _quantiles(x: np.ndarray) -> dict[str, float]:
    return {f"p{q}": float(np.percentile(x, q)) for q in (10, 25, 50, 75, 90, 99)}


def compare() -> Path:
    runs = {p.stem: json.loads(p.read_text()) for p in sorted(OUT.glob("*.json"))}
    for need in ("pre-a", "pre-b", "post"):
        if need not in runs:
            raise SystemExit(f"missing capture {need!r} in {OUT}")
    out: dict[str, Any] = {"directions": {}}
    ok = True
    for d in ("up", "down"):
        x = {k: _expand(runs[k]["length_counts"][d]) for k in ("pre-a", "pre-b", "post")}
        base = ks(x["pre-a"], x["pre-b"])
        limit = max(KS_FLOOR, KS_FACTOR * base)
        post = {k: ks(x["post"], x[k]) for k in ("pre-a", "pre-b")}
        passed = all(v <= limit for v in post.values())
        ok &= passed
        out["directions"][d] = {
            "packets": {k: int(len(v)) for k, v in x.items()},
            "quantiles": {k: _quantiles(v) for k, v in x.items()},
            "ks_pre_a_vs_pre_b": round(base, 4),
            "ks_post_vs_pre": {k: round(v, 4) for k, v in post.items()},
            "limit": round(limit, 4),
            "pass": passed,
        }
    doc = {
        "provenance": {
            "experiment": "phase7-mode0-regression",
            "label": "LIVE",
            "created_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
            "git_sha": git_sha(),
            "captures": {
                k: {"git_sha": v["git_sha"], "at": v["created_at"]} for k, v in runs.items()
            },
        },
        "workload": WORKLOAD,
        "rule": f"KS(post, pre-x) <= max({KS_FLOOR}, {KS_FACTOR} x KS(pre-a, pre-b)) per direction",
        **out,
        "pass": ok,
    }
    path = OUT.parent / "mode0_regression.json"
    path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({d: out["directions"][d] | {"quantiles": "…"} for d in out["directions"]}))
    print(f"pass: {ok} -> {path}")
    return path


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("capture")
    c.add_argument("--label", required=True, choices=["pre-a", "pre-b", "post"])
    sub.add_parser("compare")
    args = ap.parse_args()
    capture(args.label) if args.cmd == "capture" else compare()


if __name__ == "__main__":
    main()
