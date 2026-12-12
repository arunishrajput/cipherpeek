"""Operator-side HTTP APIs (ARCHITECTURE §4, §6.4–§6.5). They run in the same event loop as the
tunnel, on host-local ports, and are never carried over the observed link.

client :7001  GET /health · GET /status · GET /counters · PUT /mode
exit   :7003  GET /health · GET /stats
"""

from typing import Any

from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from cipherpeek.tunnel.client import SUPPORTED_MODES, TunnelClient
from cipherpeek.tunnel.exit import ExitServer

MAX_MODE = 2  # Mode 0 off, Mode 1 naive padding, Mode 2 morphing (ARCHITECTURE §6.3)


class ModeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: int = Field(ge=0, le=MAX_MODE)


def _app(title: str) -> FastAPI:
    return FastAPI(title=title, docs_url=None, redoc_url=None, openapi_url=None)


def create_client_app(client: TunnelClient) -> FastAPI:
    app = _app("CipherPeek tunnel client")

    @app.get("/health")
    def health(response: Response) -> dict[str, Any]:
        # 503 until the tunnel is up, so `docker compose up --wait` means "tunnel established".
        if not client.connected:
            response.status_code = 503
        return {"ok": client.connected, "tunnel": client.status()["tunnel"]["state"]}

    @app.get("/status")
    def status() -> dict[str, Any]:
        return client.status()

    @app.get("/counters")
    def counters() -> dict[str, int]:
        return client.counters.as_dict()

    @app.put("/mode")
    def set_mode(req: ModeRequest) -> dict[str, Any]:
        if req.mode not in SUPPORTED_MODES:
            raise HTTPException(409, f"mode {req.mode} is not available yet (Phase 1 is Mode 0)")
        client.mode = req.mode
        return client.status()

    return app


def create_exit_app(exit_server: ExitServer) -> FastAPI:
    app = _app("CipherPeek tunnel exit")

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "sessions": len(exit_server.sessions)}

    @app.get("/stats")
    def stats() -> dict[str, Any]:
        return exit_server.stats()

    return app
