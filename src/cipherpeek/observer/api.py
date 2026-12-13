"""Observer HTTP API and WebSocket on :7002 (ARCHITECTURE §10). Host-local only (compose publishes
it on 127.0.0.1); it is never carried over the observed link.

GET /health · GET /status
"""

from typing import Any

from fastapi import FastAPI, Response

from cipherpeek.observer.service import ObserverService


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

    return app
