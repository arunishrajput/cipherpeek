"""The console's HTTP API, UI WebSocket and static files on host :8080 (ARCHITECTURE §14).

GET  /api/state        UI settings, the site picker's sites, the current status
GET  /api/sites        site ids with their kind and look-alike group (never URLs)
POST /api/visit        {site_id}: open it in the shared headed launcher (one at a time)
POST /api/mode         {mode}: forwarded to the client (PUT /mode)
POST /api/attacker     {attacker: baseline|aware, algo?}: forwarded to the observer (POST /model)
POST /api/source       {kind: live} | {kind: replay, playlist, speed?, loop?}: to the observer
POST /api/act          {act_id, speed?}: an act preset (configs/demo.yaml). Live: tunnel mode +
                       attacker. Replay: attacker + that act's playlist (task 11.5)
POST /api/reset        back to the Act 1 start: live source if possible, mode 0, baseline;
                       clears the dashboard's history and last visit (the next judge)
GET  /api/playlists    replay playlists on disk (names only)
GET  /api/results      results-view cards, read from results/ now
GET  /api/results/index results/index.json (every figure + label + provenance), 404 until make eval
WS   /ws               snapshot, then packets (~20 Hz), status (~2 Hz), observer events, visits
GET  /results/<path>   figures and JSON from results/
GET  /                 the built dashboard (dashboard/web/dist)
"""

import json
import re
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, PositiveFloat

from cipherpeek.collector.config import SitesConfig
from cipherpeek.console.acts import DemoConfig, load_demo_config
from cipherpeek.console.config import ConsoleConfig
from cipherpeek.console.hub import Hub
from cipherpeek.console.links import Control, ControlError
from cipherpeek.console.results import load_cards, load_index
from cipherpeek.console.stream import ATTACKERS, attacker_mode_tag
from cipherpeek.console.visits import VisitBusy, VisitWorker

PLAYLIST_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
MAX_MODE = 2

NO_UI_PAGE = """<!doctype html><meta charset="utf-8"><title>CipherPeek console</title>
<body style="font:16px system-ui;background:#0D1321;color:#E9EEF6;padding:3rem">
<h1>The dashboard isn't built yet</h1><p>Run <code>make web</code>, then reload this page.
The API is up: <a style="color:#4DA8FF" href="/api/state">/api/state</a></p></body>"""


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class VisitBody(_Body):
    site_id: str


class ModeBody(_Body):
    mode: int = Field(ge=0, le=MAX_MODE)


class AttackerBody(_Body):
    attacker: Literal["baseline", "aware"]
    algo: str | None = None


class ActBody(_Body):
    act_id: str
    speed: PositiveFloat | None = None


class SourceBody(_Body):
    kind: Literal["live", "replay"]
    playlist: str | None = None
    speed: PositiveFloat | None = None
    loop: bool = False


def site_list(sites: SitesConfig) -> list[dict[str, str]]:
    """What the picker shows: ids (labels, never hosts), kind and look-alike group."""
    order = {"monitored": 0, "unmonitored": 1}
    rows = [{"id": s.id, "kind": s.kind, "group": s.group_hint} for s in sites.sites]
    return sorted(rows, key=lambda r: order.get(r["kind"], 2))  # stable: sites.yaml order


def playlists(pdir: Path) -> list[str]:
    if not pdir.is_dir():
        return []
    return sorted(p.stem for p in pdir.glob("*.json") if PLAYLIST_NAME.fullmatch(p.stem))


def create_console_app(
    cfg: ConsoleConfig,
    hub: Hub,
    control: Control,
    worker: VisitWorker,
    sites: SitesConfig,
    root: Path,
    demo: DemoConfig | None = None,
) -> FastAPI:
    demo = demo or load_demo_config()
    app = FastAPI(title="CipherPeek console", docs_url=None, redoc_url=None, openapi_url=None)
    by_id = {s.id: s for s in sites.sites}
    pdir = root / cfg.service.playlist_dir

    async def forward(call: Any) -> dict[str, Any]:
        try:
            return await call
        except ControlError as exc:
            raise HTTPException(exc.status, exc.detail) from exc

    @app.get("/api/state")
    def state() -> dict[str, Any]:
        return {
            "ui": cfg.ui.model_dump(),
            "sites": site_list(sites),
            "attackers": list(ATTACKERS),
            "acts": [a.model_dump() for a in demo.acts],
            "status": hub.status_message(),
        }

    @app.get("/api/sites")
    def get_sites() -> list[dict[str, str]]:
        return site_list(sites)

    @app.post("/api/visit", status_code=202)
    def visit(body: VisitBody) -> dict[str, Any]:
        site = by_id.get(body.site_id)
        if site is None:
            raise HTTPException(404, f"unknown site {body.site_id!r}")
        obs = hub.components["observer"].data
        if obs is None:
            raise HTTPException(503, "the observer is unreachable; start the stack (make up)")
        if obs.get("source") != "live":
            raise HTTPException(409, "the observer is replaying; switch the source to live first")
        if hub.visit_busy():
            raise HTTPException(409, "a visit is already running")
        try:
            req = worker.submit(site.id, site.kind, site.url)
        except VisitBusy as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"visit_id": req.visit_id, "site_id": req.site_id, "kind": req.kind}

    def active_model() -> dict[str, Any] | None:
        models = (hub.components["models"].data or {}).get("models", [])
        return next((m for m in models if m.get("active")), None)

    @app.post("/api/mode")
    async def mode(body: ModeBody) -> dict[str, Any]:
        """Switch the tunnel live. A defense-aware attacker follows the mode: it moves to the
        model retrained on the new mode, or to the baseline (Mode 0, or none loaded)."""
        st = await forward(control.set_mode(body.mode))
        out: dict[str, Any] = {"mode": st.get("mode"), "mode_tag": st.get("mode_tag")}
        active = active_model()
        if active and active.get("attacker") == "aware" and st.get("mode_tag"):
            algo, tag = active.get("algo"), st["mode_tag"]
            try:
                if body.mode == 0:
                    raise ControlError(404, "Mode 0 has no separate defense-aware model")
                out["model"] = await control.set_model(tag, "aware", algo)
            except ControlError:
                out["model"] = await forward(control.set_model("m0", "baseline", algo))
        return out

    @app.post("/api/attacker")
    async def attacker(body: AttackerBody) -> dict[str, Any]:
        client = hub.components["client"].data
        if body.attacker == "aware" and client is None:
            raise HTTPException(503, "the tunnel client is unreachable, so the mode is unknown")
        mode_tag = (client.get("mode_tag") or f"m{client['mode']}") if client else "m0"
        tag = attacker_mode_tag(body.attacker, mode_tag)
        return await forward(control.set_model(tag, body.attacker, body.algo))

    @app.post("/api/source")
    async def source(body: SourceBody) -> dict[str, Any]:
        if body.kind == "live":
            if body.playlist is not None:
                raise HTTPException(422, "a playlist applies to kind=replay only")
            return await forward(control.set_source({"kind": "live"}))
        if body.playlist is None or not PLAYLIST_NAME.fullmatch(body.playlist):
            raise HTTPException(422, "a replay needs a playlist name from /api/playlists")
        req: dict[str, Any] = {"kind": "replay", "playlist": body.playlist, "loop": body.loop}
        if body.speed is not None:
            req["speed"] = body.speed
        # An act's playlist holds one mode's recorded traces: replayed against another mode's
        # model they all read UNKNOWN (P11 dry run). The model follows the act, first.
        acts = [a for a in demo.acts if a.playlist == body.playlist]
        if not acts:
            return await forward(control.set_source(req))
        current = active_model() or {}
        a = next((x for x in acts if x.attacker == current.get("attacker")), acts[0])
        model_tag = attacker_mode_tag(a.attacker, a.mode_tag)
        algo = current.get("algo") or demo.algo
        model = await forward(control.set_model(model_tag, a.attacker, algo))
        return {**await forward(control.set_source(req)), "model": model}

    @app.post("/api/act")
    async def act(body: ActBody) -> dict[str, Any]:
        """One click per act. Live: switch the tunnel (the client's own mode tag picks the aware
        model). Replay: the act's playlist against the act's attacker (the model first, so the
        first replayed trace already meets it)."""
        try:
            a = demo.act(body.act_id)
        except KeyError as exc:
            raise HTTPException(404, f"unknown act {body.act_id!r}") from exc
        if hub.visit_busy():
            raise HTTPException(409, "a visit is running: wait for its final verdict")
        obs = hub.components["observer"].data
        if obs is None:
            raise HTTPException(503, "the observer is unreachable; start the stack (make up)")
        out: dict[str, Any] = {"act": a.id}
        if obs.get("source") == "live":
            client = hub.components["client"].data
            if client is None:
                raise HTTPException(503, "the tunnel client is unreachable (make up)")
            tag = client.get("mode_tag") or f"m{client.get('mode')}"
            if client.get("mode") != a.mode:
                st = await forward(control.set_mode(a.mode))
                tag = st.get("mode_tag") or f"m{a.mode}"
            out["mode"] = a.mode
            model_tag = attacker_mode_tag(a.attacker, tag)
            out["model"] = await forward(control.set_model(model_tag, a.attacker, demo.algo))
            return out
        model_tag = attacker_mode_tag(a.attacker, a.mode_tag)
        out["model"] = await forward(control.set_model(model_tag, a.attacker, demo.algo))
        req: dict[str, Any] = {"kind": "replay", "playlist": a.playlist, "loop": False}
        if body.speed is not None:
            req["speed"] = body.speed
        out["source"] = await forward(control.set_source(req))
        return out

    @app.post("/api/reset")
    async def reset() -> dict[str, Any]:
        if hub.visit_busy():
            raise HTTPException(409, "a visit is running: wait for its final verdict")
        out: dict[str, Any] = {}
        obs = hub.components["observer"].data or {}
        if obs.get("source") == "replay":
            try:
                out["source"] = await control.set_source({"kind": "live"})
            except ControlError:
                out["source"] = None  # host-only replay (rung C) has no live capture
        if hub.components["client"].data is not None:
            out["mode"] = (await forward(control.set_mode(0))).get("mode")
        out["model"] = await forward(control.set_model("m0", "baseline", demo.algo))
        hub.reset_view()
        return out

    @app.get("/api/playlists")
    def get_playlists() -> list[str]:
        return playlists(pdir)

    @app.get("/api/results")
    def results() -> list[dict[str, Any]]:
        return load_cards(cfg.results, root)

    @app.get("/api/results/index")
    def results_index() -> dict[str, Any]:
        index = load_index(root)
        if index is None:
            raise HTTPException(404, "results/index.json not generated yet: run `make eval`")
        return index

    @app.websocket("/ws")
    async def ws(websocket: WebSocket) -> None:
        await websocket.accept()
        client = hub.add_client()
        try:
            await websocket.send_text(_dumps(hub.snapshot()) or "{}")
            while True:
                text = _dumps(await client.queue.get())
                if text is None:
                    client.dropped += 1  # not valid JSON for a browser (NaN/inf)
                    continue
                await websocket.send_text(text)
        except (WebSocketDisconnect, RuntimeError, OSError):
            pass
        finally:
            hub.remove_client(client)

    results_dir = root / "results"
    if results_dir.is_dir():
        app.mount("/results", StaticFiles(directory=results_dir), name="results")
    dist = root / cfg.service.dist_dir
    if (dist / "index.html").exists():
        app.mount("/", StaticFiles(directory=dist, html=True), name="ui")
    else:

        @app.get("/", response_class=HTMLResponse)
        def no_ui() -> str:
            return NO_UI_PAGE

    return app


def _dumps(msg: dict[str, Any]) -> str | None:
    try:
        return json.dumps(msg, separators=(",", ":"), allow_nan=False)
    except ValueError:
        return None
