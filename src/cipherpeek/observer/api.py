"""Observer HTTP API and WebSocket on :7002 (ARCHITECTURE §10). Host-local only (compose publishes
it on 127.0.0.1); it is never carried over the observed link.

GET  /health               200 while capturing, else 503
GET  /status               capture counters, segmenter state, active recording, WS clients
GET  /idle                 seconds since the last payload-carrying tunnel packet
POST /record/arm           {trace_id, rel_path, timeout_s}: write the next complete segment
GET  /record/{trace_id}    recording state + segment stats
WS   /ws/events            hello, packet batches [[t, direction, length], …], segment start/end

Models (POST /model, GET /models) and the replay source arrive in Phase 5.
"""

import asyncio
import contextlib
import time
from typing import Any

from fastapi import FastAPI, HTTPException, Response, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, PositiveFloat

from cipherpeek.observer.recorder import RecordConflict
from cipherpeek.observer.service import ObserverService


class ArmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    trace_id: str
    rel_path: str
    timeout_s: PositiveFloat


def create_observer_app(service: ObserverService) -> FastAPI:
    app = FastAPI(title="CipherPeek observer", docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/health")
    def health(response: Response) -> dict[str, Any]:
        # 503 until the capture is running, so `docker compose up --wait` means "capturing".
        if not service.healthy:
            response.status_code = 503
        return {"ok": service.healthy, "capturing": service.source.capturing}

    @app.get("/status")
    def status() -> dict[str, Any]:
        return service.status()

    @app.get("/idle")
    def idle() -> dict[str, Any]:
        return {"idle_s": service.idle_s(), "capturing": service.source.capturing}

    @app.post("/record/arm")
    def arm(req: ArmRequest) -> dict[str, Any]:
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
