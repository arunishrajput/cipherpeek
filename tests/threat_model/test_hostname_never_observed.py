"""THREAT_MODEL §4–§6 (integration): hostnames requested through the tunnel never appear in what the
observer produces: trace files, its logs, its WebSocket stream or its API answers.

Three markers cross the tunnel inside TLS: a network alias of the test origin (a full HTTPS page
load succeeds under that name), a per-run random URL path, and a per-run random hostname that fails
DNS at the exit (it still travels in an OPEN frame). The tunnel endpoint addresses must not appear
either: the capture parser uses them once, to derive direction, and drops them.
"""

import json
import shutil
import uuid
from types import ModuleType

import httpx
import pytest
import yaml
from stackutil import (
    CLIENT_IP,
    DATA_DIR,
    EXIT_IP,
    OBS,
    OBSERVER_API,
    arm,
    observer_logs,
    record_ws,
    socks_client,
    wait_observer_idle,
    wait_record,
)

from cipherpeek.common.paths import repo_root

pytestmark = pytest.mark.integration


def marker_alias() -> str:
    compose = yaml.safe_load((repo_root() / "deploy" / "compose.yaml").read_text())
    (alias,) = compose["services"]["origin"]["networks"]["egressnet"]["aliases"]
    return alias


def test_hostnames_never_reach_observer_outputs(origin: ModuleType) -> None:
    alias = marker_alias()
    token = uuid.uuid4().hex  # random URL path
    bogus = f"cpk-{uuid.uuid4().hex[:16]}.invalid"  # random hostname, NXDOMAIN at the exit
    trace_id = f"itest{uuid.uuid4().hex[:12]}"
    rel = f"traces/itest/m0/r00/{trace_id}.parquet"

    wait_observer_idle(OBS.segmenter.idle_gap_s + 0.5)
    with record_ws() as ws:
        arm(trace_id, rel)
        with socks_client() as http:
            assert http.get(f"https://{alias}/page.html").status_code == 200
            for name in origin.ASSETS:
                assert http.get(f"https://{alias}/assets/{name}").status_code == 200
            assert http.get(f"https://{alias}/{token}").status_code == 404
        rec = wait_record(trace_id)
        with socks_client() as http, pytest.raises(httpx.HTTPError):
            http.get(f"https://{bogus}/{token}")  # the exit can't resolve it: SOCKS failure
        wait_observer_idle(1.0)

    path = DATA_DIR / rel
    try:
        assert rec["state"] == "done", rec
        assert rec["n_packets"] >= OBS.segmenter.min_packets
        outputs = {
            "trace file": path.read_bytes(),
            "WebSocket stream": "\n".join(ws.raw).encode(),
            "observer logs": observer_logs().encode(),
            "GET /status": httpx.get(f"{OBSERVER_API}/status", timeout=5).content,
            "GET /record": json.dumps(rec).encode(),
        }
        assert len(ws.packets()) >= rec["n_packets"]  # the stream really carried the load
        for where, blob in outputs.items():
            for needle in (alias, bogus, token, EXIT_IP, CLIENT_IP):
                assert needle.encode() not in blob, f"{needle!r} found in {where}"
    finally:
        path.unlink(missing_ok=True)
        shutil.rmtree(DATA_DIR / "traces" / "itest", ignore_errors=True)
