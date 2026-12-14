"""Task 6.1: console config, results cards, REST/WS API (with fake stack APIs) and the judge-visit
worker (with a fake browser session)."""

import contextlib
import json
import threading
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from cipherpeek.collector.config import load_collector_config, load_sites
from cipherpeek.common.config import load_yaml
from cipherpeek.common.paths import repo_root
from cipherpeek.console import results
from cipherpeek.console.api import create_console_app, playlists, site_list
from cipherpeek.console.config import Results, load_console_config
from cipherpeek.console.hub import Hub
from cipherpeek.console.links import Control
from cipherpeek.console.visits import VisitBusy, VisitWorker

CFG = load_console_config()
SITES = load_sites()


# --- config ----------------------------------------------------------------------------------


def test_endpoints_match_the_stack() -> None:
    ep, col = CFG.endpoints, load_collector_config().endpoints
    tunnel, observer = load_yaml("tunnel"), load_yaml("observer")
    assert ep.client_api == col.client_api
    assert ep.observer_api == col.observer_api
    assert ep.exit_api.endswith(f":{tunnel['exit']['stats_port']}")
    assert ep.observer_ws == ep.observer_api.replace("http://", "ws://") + "/ws/events"
    assert CFG.service.playlist_dir == observer["replay"]["playlist_dir"]
    assert CFG.service.host == "127.0.0.1"  # host-local only


# --- results cards ---------------------------------------------------------------------------


def test_pointer() -> None:
    doc = {"a": {"rf/final": [10, {"x": 1}]}, "t~": 2}
    assert results.resolve_pointer(doc, "/a/rf~1final/1/x") == 1
    assert results.resolve_pointer(doc, "/t~0") == 2
    for bad in ("/a/missing", "/a/rf~1final/9", "a"):
        with pytest.raises(KeyError):
            results.resolve_pointer(doc, bad)


def test_every_configured_value_resolves_in_the_committed_results() -> None:
    results.check_paths(CFG.results)
    for card in results.load_cards(CFG.results, repo_root()):
        assert card["exists"], card["source"]
        assert card["provenance"].get("label") in ("LIVE", "SIMULATED", "REPLAY"), card["id"]
        for v in card["values"]:
            assert v["value"] is not None, v["source"]
            assert v["source"].startswith(card["source"] + "#/")
        for img in card["images"]:
            assert img["exists"], img["path"]


def test_missing_results_show_as_null(tmp_path: Path) -> None:
    cfg = Results.model_validate(
        {
            "cards": [
                {
                    "id": "x",
                    "title": "X",
                    "json": "results/nope.json",
                    "images": ["results/nope.png"],
                    "values": [{"label": "v", "pointer": "/a", "format": "int"}],
                }
            ]
        }
    )
    (card,) = results.load_cards(cfg, tmp_path)
    assert not card["exists"] and card["error"] == "not generated yet"
    assert card["values"][0]["value"] is None and not card["images"][0]["exists"]


def test_cards_may_only_read_results() -> None:
    bad = Results.model_validate(
        {
            "cards": [
                {"id": "x", "title": "X", "json": "configs/live.yaml", "images": [], "values": []}
            ]
        }
    )
    with pytest.raises(ValueError):
        results.check_paths(bad)


# --- sites / playlists -----------------------------------------------------------------------


def test_site_list_has_labels_only() -> None:
    rows = site_list(SITES)
    assert {r["id"] for r in rows} == {s.id for s in SITES.sites}
    assert all(set(r) == {"id", "kind", "group"} for r in rows)
    assert all("." not in r["id"] and "/" not in r["id"] for r in rows)
    kinds = [r["kind"] for r in rows]
    assert kinds == sorted(kinds, key=lambda k: k != "monitored")  # monitored first


def test_playlists_lists_safe_names(tmp_path: Path) -> None:
    (tmp_path / "act1.json").write_text("{}")
    (tmp_path / ".hidden.json").write_text("{}")
    (tmp_path / "notes.txt").write_text("")
    assert playlists(tmp_path) == ["act1"]
    assert playlists(tmp_path / "missing") == []


# --- API -------------------------------------------------------------------------------------


class FakeStack:
    """The client and observer control APIs, recording every request."""

    def __init__(self, modes: dict[int, str] | None = None, aware: set[str] | None = None) -> None:
        self.requests: list[tuple[str, str, dict]] = []
        self.modes = modes or {0: "m0"}  # mode -> the client's mode tag
        self.aware = aware or set()  # mode tags with a loaded defense-aware model

    def __call__(self, req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content) if req.content else {}
        self.requests.append((req.method, str(req.url), body))
        path = req.url.path
        if path == "/mode":
            if body["mode"] not in self.modes:
                return httpx.Response(409, json={"detail": "mode 1 is not available yet"})
            return httpx.Response(
                200, json={"mode": body["mode"], "mode_tag": self.modes[body["mode"]]}
            )
        if path == "/model":
            if body["attacker"] != "baseline" and body["mode_tag"] not in self.aware:
                return httpx.Response(404, json={"detail": "no such model"})
            return httpx.Response(200, json={**body, "algo": body.get("algo", "rf")})
        if path == "/source":
            return httpx.Response(200, json={"kind": body["kind"]})
        return httpx.Response(404, json={"detail": "not found"})


class FakeWorker:
    def __init__(self) -> None:
        self.submitted: list[tuple[str, str, str]] = []

    def submit(self, site_id: str, kind: str, url: str):
        self.submitted.append((site_id, kind, url))
        return type("R", (), {"visit_id": "v1", "site_id": site_id, "kind": kind})()


def observer_status(source: str = "live") -> dict:
    return {"source": source, "capturing": True, "now": 1.0, "segmenter": {}, "capture": {}}


@pytest.fixture
def app_env(tmp_path: Path):
    stack = FakeStack()
    http = httpx.AsyncClient(transport=httpx.MockTransport(stack))
    hub = Hub(CFG, lambda _t: None, None)
    worker = FakeWorker()
    app = create_console_app(CFG, hub, Control(CFG.endpoints, http), worker, SITES, tmp_path)
    return TestClient(app), hub, stack, worker


def test_visit_checks(app_env) -> None:
    client, hub, _stack, worker = app_env
    site = SITES.by_kind("monitored")[0]
    assert client.post("/api/visit", json={"site_id": "nope"}).status_code == 404
    assert client.post("/api/visit", json={"site_id": site.id}).status_code == 503
    hub.set_component("observer", observer_status("replay"), None)
    assert client.post("/api/visit", json={"site_id": site.id}).status_code == 409
    hub.set_component("observer", observer_status("live"), None)
    r = client.post("/api/visit", json={"site_id": site.id})
    assert r.status_code == 202 and r.json() == {
        "visit_id": "v1",
        "site_id": site.id,
        "kind": "monitored",
    }
    assert worker.submitted == [(site.id, "monitored", site.url)]
    assert "://" not in r.text  # the URL stays server-side


def test_mode_attacker_source_are_forwarded(app_env) -> None:
    client, hub, stack, _ = app_env
    assert client.post("/api/mode", json={"mode": 0}).json() == {"mode": 0, "mode_tag": "m0"}
    r = client.post("/api/mode", json={"mode": 1})
    assert r.status_code == 409 and "not available" in r.json()["detail"]
    assert client.post("/api/mode", json={"mode": 3}).status_code == 422
    r = client.post("/api/attacker", json={"attacker": "baseline", "algo": "xgb"})
    assert r.status_code == 200 and r.json()["mode_tag"] == "m0"
    assert client.post("/api/attacker", json={"attacker": "aware"}).status_code == 503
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
    assert client.post("/api/attacker", json={"attacker": "aware"}).status_code == 404
    assert client.post("/api/source", json={"kind": "replay"}).status_code == 422
    assert (
        client.post("/api/source", json={"kind": "replay", "playlist": "../x"}).status_code == 422
    )
    r = client.post("/api/source", json={"kind": "replay", "playlist": "act1", "speed": 2})
    assert r.status_code == 200
    assert stack.requests[-1][2] == {
        "kind": "replay",
        "playlist": "act1",
        "loop": False,
        "speed": 2.0,
    }


def test_a_defense_aware_attacker_follows_the_mode(tmp_path: Path) -> None:
    tag = "m1-0123abcd"
    stack = FakeStack(modes={0: "m0", 1: tag}, aware={tag})
    http = httpx.AsyncClient(transport=httpx.MockTransport(stack))
    hub = Hub(CFG, lambda _t: None, None)
    app = create_console_app(CFG, hub, Control(CFG.endpoints, http), FakeWorker(), SITES, tmp_path)
    client = TestClient(app)
    hub.set_component(
        "client",
        {
            "mode": 1,
            "mode_tag": tag,
            "tunnel": {"state": "connected", "connects": 1},
            "streams": {"active": 0},
            "counters": {},
        },
        None,
    )
    r = client.post("/api/attacker", json={"attacker": "aware"})
    assert r.status_code == 200 and r.json()["mode_tag"] == tag  # the exact mode + config
    active = {"mode_tag": tag, "attacker": "aware", "algo": "xgb", "loaded": True, "active": True}
    hub.set_component("models", {"models": [active]}, None)
    out = client.post("/api/mode", json={"mode": 0}).json()
    assert out["model"] == {"mode_tag": "m0", "attacker": "baseline", "algo": "xgb"}
    out = client.post("/api/mode", json={"mode": 1}).json()  # (models still say aware is active)
    assert out["model"] == {"mode_tag": tag, "attacker": "aware", "algo": "xgb"}
    hub.set_component("models", {"models": [{**active, "attacker": "baseline"}]}, None)
    assert "model" not in client.post("/api/mode", json={"mode": 0}).json()  # baseline stays


def test_component_down_is_503(tmp_path: Path) -> None:
    def refuse(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=req)

    http = httpx.AsyncClient(transport=httpx.MockTransport(refuse))
    hub = Hub(CFG, lambda _t: None, None)
    app = create_console_app(CFG, hub, Control(CFG.endpoints, http), FakeWorker(), SITES, tmp_path)
    r = TestClient(app).post("/api/mode", json={"mode": 0})
    assert r.status_code == 503 and "unreachable" in r.json()["detail"]


def test_state_results_ui_and_ws_snapshot(app_env, tmp_path: Path) -> None:
    client, hub, _, _ = app_env
    state = client.get("/api/state").json()
    assert state["ui"]["waveform_window_s"] == CFG.ui.waveform_window_s
    assert len(state["sites"]) == len(SITES.sites)
    assert client.get("/api/results").status_code == 200
    assert "make web" in client.get("/").text  # no dist/ in tmp_path
    with client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "snapshot"
        hub.broadcast({"type": "status", "x": 1})
        assert ws.receive_json() == {"type": "status", "x": 1}


def test_serves_the_built_ui_and_results_files(tmp_path: Path) -> None:
    (tmp_path / "dashboard/web/dist").mkdir(parents=True)
    (tmp_path / "dashboard/web/dist/index.html").write_text("<html>ui</html>")
    (tmp_path / "results/exp1").mkdir(parents=True)
    (tmp_path / "results/exp1/a.png").write_bytes(b"png")
    http = httpx.AsyncClient(transport=httpx.MockTransport(FakeStack()))
    hub = Hub(CFG, lambda _t: None, None)
    app = create_console_app(CFG, hub, Control(CFG.endpoints, http), FakeWorker(), SITES, tmp_path)
    c = TestClient(app)
    assert c.get("/").text == "<html>ui</html>"
    assert c.get("/results/exp1/a.png").content == b"png"
    assert c.get("/results/../configs/live.yaml").status_code == 404


def test_results_index_lists_every_committed_figure() -> None:
    """Task 10.7: the gallery reads results/index.json, which must cover every PNG in results/."""
    index = results.load_index(repo_root())
    assert index is not None, "run `make eval` (results/index.json)"
    figs = [f for g in index["groups"] for f in g["files"] if f["type"] == "figure"]
    rels = (p.relative_to(repo_root()) for p in (repo_root() / "results").rglob("*.png"))
    # hidden dirs inside the repo only: the checkout itself may live under one (~/.cache/…)
    on_disk = {r.as_posix() for r in rels if not any(part.startswith(".") for part in r.parts)}
    assert {f["path"] for f in figs} == on_disk
    assert all(f["exists"] and f["url"] == "/" + f["path"] for f in figs)
    assert all(f["label"] for f in figs)  # every figure shows its LIVE / SIMULATED label


def test_results_index_endpoint(tmp_path: Path) -> None:
    http = httpx.AsyncClient(transport=httpx.MockTransport(FakeStack()))
    hub = Hub(CFG, lambda _t: None, None)
    app = create_console_app(CFG, hub, Control(CFG.endpoints, http), FakeWorker(), SITES, tmp_path)
    c = TestClient(app)
    assert c.get("/api/results/index").status_code == 404  # not generated yet
    (tmp_path / "results/exp1").mkdir(parents=True)
    (tmp_path / "results/exp1/a.png").write_bytes(b"png")
    files = [
        {"path": "results/exp1/a.png", "type": "figure", "label": "LIVE"},
        {"path": "results/exp1/gone.png", "type": "figure", "label": "LIVE"},
        {"path": "configs/live.yaml", "type": "json", "label": None},
    ]
    doc = {"counts": {}, "groups": [{"id": "exp1", "files": files}]}
    (tmp_path / "results/index.json").write_text(json.dumps(doc))
    got = c.get("/api/results/index").json()["groups"][0]["files"]
    assert [(f["url"], f["exists"]) for f in got] == [
        ("/results/exp1/a.png", True),
        ("/results/exp1/gone.png", False),
        (None, False),  # never serves anything outside results/
    ]


# --- visit worker ----------------------------------------------------------------------------

C = {"up_real": 1, "up_wire": 1, "down_real": 2, "down_wire": 2}


class FakeSession:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.counters = dict(C)

    def client_counters(self) -> dict:
        return dict(self.counters)

    def visit(self, url: str, site_id: str, progress) -> dict:
        progress("waiting", {})
        progress("launching", {})
        if self.fail:
            raise RuntimeError("browser crashed")
        progress("navigating", {})
        self.counters = {k: v + 100 for k, v in self.counters.items()}
        progress("loaded", {"page_load_ms": 900.0, "nav_error": None, "http_status": 200})
        progress("closing", {"segment_closed": True})
        return {"page_load_ms": 900.0, "segment_closed": True}


def run_worker(sessions: list[FakeSession], visits: int) -> list[dict]:
    events: list[dict] = []
    done = threading.Event()
    opened: list[int] = []

    @contextlib.contextmanager
    def factory():
        opened.append(1)
        yield sessions[len(opened) - 1]

    def post(ev: dict) -> None:
        events.append(ev)
        if ev["stage"] in ("done", "error"):
            done.set()

    w = VisitWorker(factory, post)
    w.start()
    try:
        for _ in range(visits):
            done.clear()
            w.submit("python", "monitored", "https://example.invalid/")
            with pytest.raises(VisitBusy):
                w.submit("go", "monitored", "https://example.invalid/")
            assert done.wait(5)
    finally:
        w.stop()
    events.append({"stage": "_opened", "n": len(opened)})
    return events


def test_worker_runs_one_visit_and_reads_counters_around_it() -> None:
    events = run_worker([FakeSession()], visits=2)
    stages = [e["stage"] for e in events]
    one = ["queued", "waiting", "launching", "navigating", "loaded", "closing", "done"]
    assert stages == ["queued", "starting", *one[1:], *one, "_opened"]
    launch = next(e for e in events if e["stage"] == "launching")
    done = next(e for e in events if e["stage"] == "done")
    assert launch["counters_before"] == C
    assert done["counters_after"]["down_wire"] == C["down_wire"] + 100
    assert events[-1]["n"] == 1  # the browser session is kept between visits
    assert all("url" not in e for e in events)


def test_worker_rebuilds_the_session_after_a_failure() -> None:
    events = run_worker([FakeSession(fail=True), FakeSession()], visits=2)
    stages = [e["stage"] for e in events]
    assert "error" in stages and stages.count("done") == 1
    assert events[-1]["n"] == 2


# --- act presets + reset (task 11.5) ---------------------------------------------------------


def act_env(tmp_path: Path, source: str = "live", client_mode: int | None = 0):
    from cipherpeek.console.acts import load_demo_config

    demo = load_demo_config()
    m1 = next(a.mode_tag for a in demo.acts if a.mode == 1)
    m2 = next(a.mode_tag for a in demo.acts if a.mode == 2)
    stack = FakeStack(modes={0: "m0", 1: m1, 2: m2}, aware={m1, m2})
    http = httpx.AsyncClient(transport=httpx.MockTransport(stack))
    hub = Hub(CFG, lambda _t: None, None)
    app = create_console_app(
        CFG, hub, Control(CFG.endpoints, http), FakeWorker(), SITES, tmp_path, demo
    )
    hub.set_component("observer", observer_status(source), None)
    if client_mode is not None:
        tag = {0: "m0", 1: m1, 2: m2}[client_mode]
        hub.set_component(
            "client",
            {
                "mode": client_mode,
                "mode_tag": tag,
                "tunnel": {"state": "connected", "connects": 1},
                "streams": {"active": 0},
                "counters": {},
            },
            None,
        )
    return TestClient(app), hub, stack, demo


def test_state_lists_the_acts(tmp_path: Path) -> None:
    client, _hub, _stack, demo = act_env(tmp_path)
    acts = client.get("/api/state").json()["acts"]
    assert [a["id"] for a in acts] == [a.id for a in demo.acts]


def test_live_act_switches_mode_then_the_attacker(tmp_path: Path) -> None:
    client, _hub, stack, demo = act_env(tmp_path)
    a = next(x for x in demo.acts if x.mode == 2 and x.attacker == "aware")
    r = client.post("/api/act", json={"act_id": a.id})
    assert r.status_code == 200
    assert [(m, u.rsplit("/", 1)[1], b) for m, u, b in stack.requests] == [
        ("PUT", "mode", {"mode": 2}),
        ("POST", "model", {"mode_tag": a.mode_tag, "attacker": "aware", "algo": demo.algo}),
    ]
    assert client.post("/api/act", json={"act_id": "nope"}).status_code == 404


def test_live_act_keeps_the_mode_when_it_already_matches(tmp_path: Path) -> None:
    client, _hub, stack, demo = act_env(tmp_path, client_mode=1)
    a = next(x for x in demo.acts if x.mode == 1 and x.attacker == "baseline")
    assert client.post("/api/act", json={"act_id": a.id}).status_code == 200
    assert [u.rsplit("/", 1)[1] for _m, u, _b in stack.requests] == ["model"]
    assert stack.requests[0][2]["mode_tag"] == "m0"


def test_replay_act_sets_the_model_then_plays_the_acts_playlist(tmp_path: Path) -> None:
    # host-only replay (rung C): no tunnel client, yet the aware model comes from the act
    client, _hub, stack, demo = act_env(tmp_path, source="replay", client_mode=None)
    a = next(x for x in demo.acts if x.mode == 1 and x.attacker == "aware")
    assert client.post("/api/act", json={"act_id": a.id, "speed": 2}).status_code == 200
    (_m1, u1, b1), (_m2, u2, b2) = stack.requests
    assert u1.endswith("/model") and b1["mode_tag"] == a.mode_tag
    assert u2.endswith("/source")
    assert b2 == {"kind": "replay", "playlist": a.playlist, "loop": False, "speed": 2.0}


def active_models(hub: Hub, mode_tag: str, attacker: str, algo: str = "rf") -> None:
    m = {"mode_tag": mode_tag, "attacker": attacker, "algo": algo, "loaded": True, "active": True}
    hub.set_component("models", {"models": [m]}, None)


@pytest.mark.parametrize(
    ("active", "playlist", "act_attacker"),
    [
        ("aware", "act1", "baseline"),  # found in the P11 dry run: Act 1's traces vs Mode 1 aware
        ("aware", "act2", "aware"),
        ("baseline", "act2", "baseline"),
        ("aware", "act3", "aware"),
    ],
)
def test_source_replay_of_an_act_playlist_meets_that_acts_model(
    tmp_path: Path, active: str, playlist: str, act_attacker: str
) -> None:
    # The Source control replays a playlist with whatever attacker is on. Replaying recorded
    # traces of one mode against another mode's model reads UNKNOWN on every trace, so the
    # model follows the playlist's act (the attacker kept where the act has it), then the source.
    client, hub, stack, demo = act_env(tmp_path, client_mode=1)
    m1 = next(a.mode_tag for a in demo.acts if a.mode == 1)
    active_models(hub, m1 if active == "aware" else "m0", active, algo="xgb")
    a = next(x for x in demo.acts if x.playlist == playlist and x.attacker == act_attacker)
    r = client.post("/api/source", json={"kind": "replay", "playlist": playlist})
    assert r.status_code == 200
    (_m1, u1, b1), (_m2, u2, b2) = stack.requests
    want_tag = "m0" if act_attacker == "baseline" else a.mode_tag
    assert u1.endswith("/model")
    assert b1 == {"mode_tag": want_tag, "attacker": act_attacker, "algo": "xgb"}  # algo kept
    assert u2.endswith("/source") and b2["playlist"] == playlist
    assert r.json()["model"]["mode_tag"] == want_tag


def test_source_replay_of_another_playlist_keeps_the_model(tmp_path: Path) -> None:
    client, hub, stack, _demo = act_env(tmp_path, source="replay", client_mode=None)
    active_models(hub, "m0", "baseline")
    r = client.post("/api/source", json={"kind": "replay", "playlist": "smoke"})
    assert r.status_code == 200
    assert [u.rsplit("/", 1)[1] for _m, u, _b in stack.requests] == ["source"]


def test_act_and_reset_wait_for_a_running_visit(tmp_path: Path) -> None:
    client, hub, _stack, demo = act_env(tmp_path)
    hub.visit = {"visit_id": "v1", "stage": "launching"}
    assert client.post("/api/act", json={"act_id": demo.acts[0].id}).status_code == 409
    assert client.post("/api/reset").status_code == 409


def test_reset_returns_to_act1_and_clears_the_view(tmp_path: Path) -> None:
    client, hub, stack, demo = act_env(tmp_path, source="replay", client_mode=2)
    hub.visit = {"visit_id": "v1", "stage": "done", "site_id": "python"}
    hub.recent.append({"type": "segment_start", "seg_id": 1})
    with client.websocket_connect("/ws") as ws:
        ws.receive_json()  # snapshot
        out = client.post("/api/reset").json()
        assert ws.receive_json() == {"type": "reset"}
    assert out["mode"] == 0 and out["model"]["attacker"] == "baseline"
    assert [b for _m, _u, b in stack.requests] == [
        {"kind": "live"},
        {"mode": 0},
        {"mode_tag": "m0", "attacker": "baseline", "algo": demo.algo},
    ]
    assert hub.visit is None and not hub.recent
