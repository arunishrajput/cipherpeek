"""Observer HTTP API and WebSocket on :7002 (ARCHITECTURE §10). Host-local only (compose publishes
it on 127.0.0.1); it is never carried over the observed link.

GET  /health               200 while capturing, else 503
GET  /status               capture counters, segmenter state, active recording, WS clients
GET  /idle                 seconds since the last payload-carrying tunnel packet
POST /record/arm           {trace_id, rel_path, timeout_s}: write the next complete segment
GET  /record/{trace_id}    recording state + segment stats
GET  /models               every configured model (loaded or why not) and the active pair
POST /model                {mode_tag, attacker, algo?}: hot-swap; applies from the next segment
GET  /source               the active source (live | replay) and the replay's progress
POST /source               {kind: live} | {kind: replay, playlist | items, speed?, loop?, gap_s?}
WS   /ws/events            hello, packet batches [[t, direction, length], …], segment start/end,
                           predictions, model/source changes, replay items; every message
                           carries `source`
"""

import asyncio
import contextlib
import re
import time
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Response, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, PositiveFloat, ValidationError

from cipherpeek.common import paths
from cipherpeek.observer.inference import UnknownModel
from cipherpeek.observer.recorder import RecordConflict
from cipherpeek.observer.replay import PLAYLIST_VERSION, Playlist, load_playlist
from cipherpeek.observer.service import (
    SOURCE_REPLAY,
    InferenceOff,
    ObserverService,
    SourceConflict,
)

PLAYLIST_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


class ArmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    trace_id: str
    rel_path: str
    timeout_s: PositiveFloat


class ModelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode_tag: str
    attacker: str
    algo: str | None = None


class SourceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["live", "replay"]
    playlist: str | None = None  # a file name in replay.playlist_dir (e.g. "act1" or "act1.json")
    items: list[str] | None = None  # or the trace paths themselves (traces/<env>/<tag>/<round>/…)
    speed: PositiveFloat | None = None
    loop: bool = False
    gap_s: PositiveFloat | None = None


def playlist_file(playlist_dir: Path, name: str) -> Path:
    """A playlist named over the API must be a plain file name inside the playlist dir."""
    stem = name.removesuffix(".json")
    if not PLAYLIST_NAME.fullmatch(stem):
        raise ValueError(f"playlist must be a file name in {playlist_dir.name}/, got {name!r}")
    return playlist_dir / f"{stem}.json"


def create_observer_app(service: ObserverService) -> FastAPI:
    app = FastAPI(title="CipherPeek observer", docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/health")
    def health(response: Response) -> dict[str, Any]:
        # 503 until the capture is running, so `docker compose up --wait` means "capturing".
        if not service.healthy:
            response.status_code = 503
        return {"ok": service.healthy, "capturing": service.capturing, "source": service.active}

    @app.get("/status")
    def status() -> dict[str, Any]:
        return service.status()

    @app.get("/idle")
    def idle() -> dict[str, Any]:
        return {"idle_s": service.idle_s(), "capturing": service.capturing}

    @app.post("/record/arm")
    def arm(req: ArmRequest) -> dict[str, Any]:
        if service.active == SOURCE_REPLAY:
            raise HTTPException(409, "the observer is replaying; recording needs the live source")
        try:
            rec = service.recorder.arm(req.trace_id, req.rel_path, req.timeout_s, time.time())
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except RecordConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        return rec.as_dict()

    @app.get("/record/{trace_id}")
    def record(trace_id: str) -> dict[str, Any]:
        rec = service.recorder.get(trace_id)
        if rec is None:
            raise HTTPException(404, "unknown trace_id")
        return rec.as_dict()

    @app.get("/models")
    def models() -> dict[str, Any]:
        if service.bank is None:
            return {"active": None, "swaps": 0, "models": []}
        return service.bank.describe()

    @app.post("/model")
    def set_model(req: ModelRequest) -> dict[str, Any]:
        try:
            return service.set_model(req.mode_tag, req.attacker, req.algo)
        except InferenceOff as exc:
            raise HTTPException(409, str(exc)) from exc
        except UnknownModel as exc:
            raise HTTPException(404, str(exc.args[0])) from exc

    @app.get("/source")
    def source() -> dict[str, Any]:
        return service.source_info()

    @app.post("/source")
    async def set_source(req: SourceRequest) -> dict[str, Any]:
        replay = None
        if req.kind == SOURCE_REPLAY:
            if (req.playlist is None) == (req.items is None):
                raise HTTPException(422, "a replay needs exactly one of playlist or items")
            try:
                if req.playlist is not None:
                    pdir = paths.resolve(service.cfg.replay.playlist_dir)
                    pl = load_playlist(playlist_file(pdir, req.playlist))
                else:
                    pl = Playlist(playlist_version=PLAYLIST_VERSION, items=tuple(req.items or ()))
                replay = service.make_replay(pl, req.speed, req.loop, req.gap_s)
            except FileNotFoundError as exc:
                raise HTTPException(404, str(exc)) from exc
            except (ValidationError, ValueError) as exc:
                raise HTTPException(422, str(exc)) from exc
        elif req.playlist is not None or req.items is not None:
            raise HTTPException(422, "playlist/items apply to kind=replay only")
        try:
            return await service.set_source(req.kind, replay)
        except SourceConflict as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.websocket("/ws/events")
    async def events(ws: WebSocket) -> None:
        await ws.accept()
        queue = service.broadcaster.subscribe()
        try:
            await ws.send_json(service.hello())

            async def send() -> None:
                while True:
                    await ws.send_text(await queue.get())

            async def receive() -> None:  # returns when the client goes away
                with contextlib.suppress(WebSocketDisconnect):
                    while True:
                        await ws.receive_text()

            tasks = {asyncio.create_task(send()), asyncio.create_task(receive())}
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            for task in done:
                with contextlib.suppress(WebSocketDisconnect, RuntimeError):
                    task.result()
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            service.broadcaster.unsubscribe(queue)

    return app
