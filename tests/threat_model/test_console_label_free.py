"""THREAT_MODEL §5.6–§5.7 for the console (P6): the console knows the ground truth (which site a
judge visit opened, which trace a replay plays) but never hands a label, URL or host to the
observer, and the observer's packet stream reaches the UI as (t, direction, length) only.
Never weaken this test to make a feature pass (CLAUDE.md rule 1)."""

import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from cipherpeek.collector.config import load_sites
from cipherpeek.console.api import create_console_app
from cipherpeek.console.config import load_console_config
from cipherpeek.console.hub import Hub
from cipherpeek.console.links import Control
from cipherpeek.console.stream import Truth

pytestmark = pytest.mark.threat_model

CFG = load_console_config()
SITES = load_sites()
ALL = (*SITES.sites, *SITES.spares)
LABELS = {s.id for s in ALL}
HOSTS = sorted(
    {s.url for s in ALL} | {s.host for s in ALL} | {s.host.removeprefix("www.") for s in ALL}
)


class Recorder:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.requests.append(req)
        return httpx.Response(200, json={"ok": True, "mode": 0})


class Worker:
    def submit(self, site_id: str, kind: str, url: str):
        return type("R", (), {"visit_id": "v1", "site_id": site_id, "kind": kind})()


def test_no_label_or_url_reaches_the_observer_api(tmp_path: Path) -> None:
    rec = Recorder()
    http = httpx.AsyncClient(transport=httpx.MockTransport(rec))
    hub = Hub(CFG, lambda tid: Truth("python", "monitored", "replay", tid), None)
    hub.set_component("observer", {"source": "live", "now": 1.0}, None)
    hub.set_component(
        "client",
        {
            "mode": 0,
            "tunnel": {"state": "connected", "connects": 1},
            "streams": {"active": 0},
            "counters": {},
        },
        None,
    )
    client = TestClient(
        create_console_app(CFG, hub, Control(CFG.endpoints, http), Worker(), SITES, tmp_path)
    )
    for site in SITES.sites:  # every judge visit the picker can start
        assert client.post("/api/visit", json={"site_id": site.id}).status_code == 202
        hub.visit = None
    client.post("/api/attacker", json={"attacker": "baseline", "algo": "rf"})
    client.post("/api/attacker", json={"attacker": "aware"})
    client.post("/api/source", json={"kind": "replay", "playlist": "act1", "speed": 2})
    client.post("/api/source", json={"kind": "live"})
    to_observer = [r for r in rec.requests if str(r.url).startswith(CFG.endpoints.observer_api)]
    assert {r.url.path for r in to_observer} <= {"/model", "/source"}
    for r in to_observer:
        body = json.loads(r.content)
        assert set(body) <= {"mode_tag", "attacker", "algo", "kind", "playlist", "speed", "loop"}
        labels = [v for v in body.values() if isinstance(v, str) and v in LABELS]
        assert not labels, f"{r.method} {r.url.path} carries the label(s) {labels}"
        text = str(r.url) + r.content.decode()
        hosts = [h for h in HOSTS if h in text]
        assert not hosts, f"{r.method} {r.url.path} carries {hosts}"


def test_packets_reach_the_ui_as_three_fields_only() -> None:
    hub = Hub(CFG, lambda _t: None, None)
    c = hub.add_client()
    hub.on_observer_message(
        {"type": "packets", "source": "live", "events": [[1.0, 1, 517], [1.01, -1, 1448]]}
    )
    hub.flush_packets()
    msg = c.queue.get_nowait()
    assert set(msg) == {"type", "source", "events", "thinned"}
    assert all(len(e) == 3 for e in msg["events"])
    assert all(isinstance(x, int | float) for e in msg["events"] for x in e)
