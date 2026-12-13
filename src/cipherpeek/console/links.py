"""The console's connections to the stack (task 6.1): the observer WebSocket (reconnecting), the
~2 Hz status poll of client / exit / observer, the ~20 Hz packet flush, and the control calls
(mode, attacker model, source) forwarded to the component that owns them.

All three APIs are host-local operator ports; nothing here touches the observed tunnel link.
"""

import asyncio
import contextlib
import json
import logging
from typing import Any

import httpx
import websockets

from cipherpeek.console.config import Endpoints, Stream
from cipherpeek.console.hub import Hub

log = logging.getLogger(__name__)

WS_MAX_MESSAGE = 2**24  # an observer packet batch (≤ ws_batch_max_events) fits easily


async def pause(stop: asyncio.Event, seconds: float) -> None:
    """Sleep, but wake at once when the console shuts down."""
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(stop.wait(), timeout=seconds)


async def observer_ws_loop(url: str, st: Stream, hub: Hub, stop: asyncio.Event) -> None:
    backoff = st.reconnect_min_s
    while not stop.is_set():
        try:
            async with websockets.connect(url, max_size=WS_MAX_MESSAGE, open_timeout=5) as ws:
                hub.on_observer_state(True)
                backoff = st.reconnect_min_s
                async for raw in ws:
                    hub.on_observer_message(json.loads(raw))
            hub.on_observer_state(False, "observer closed the stream")
        except asyncio.CancelledError:
            raise
        except (OSError, TimeoutError, websockets.WebSocketException, ValueError) as exc:
            hub.on_observer_state(False, _short(exc))
        await pause(stop, backoff)
        backoff = min(backoff * 2, st.reconnect_max_s)


def _short(exc: BaseException) -> str:
    text = str(exc) or type(exc).__name__
    return text.splitlines()[0][:160]


async def _get(http: httpx.AsyncClient, url: str) -> tuple[dict[str, Any] | None, str | None]:
    try:
        r = await http.get(url)
        r.raise_for_status()
        return r.json(), None
    except httpx.HTTPStatusError as exc:
        return None, f"HTTP {exc.response.status_code}"
    except (httpx.HTTPError, ValueError) as exc:
        return None, "unreachable" if isinstance(exc, httpx.TransportError) else _short(exc)


async def poll_once(ep: Endpoints, http: httpx.AsyncClient, hub: Hub) -> None:
    (c, ce), (e, ee), (o, oe), (m, me) = await asyncio.gather(
        _get(http, f"{ep.client_api}/status"),
        _get(http, f"{ep.exit_api}/stats"),
        _get(http, f"{ep.observer_api}/status"),
        _get(http, f"{ep.observer_api}/models"),
    )
    hub.set_component("client", c, ce)
    hub.set_component("exit", e, ee)
    hub.set_component("observer", o, oe)
    hub.set_component("models", m, me)


async def status_loop(
    ep: Endpoints, st: Stream, http: httpx.AsyncClient, hub: Hub, stop: asyncio.Event
) -> None:
    while not stop.is_set():
        await poll_once(ep, http, hub)
        hub.broadcast(hub.status_message())
        await pause(stop, st.status_interval_s)


async def flush_loop(st: Stream, hub: Hub, stop: asyncio.Event) -> None:
    while not stop.is_set():
        hub.flush_packets()
        await pause(stop, st.ui_batch_interval_s)


class ControlError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


class Control:
    """Forwards operator actions to the component that owns them and returns its answer."""

    def __init__(self, ep: Endpoints, http: httpx.AsyncClient) -> None:
        self.ep = ep
        self.http = http

    async def _call(self, method: str, url: str, body: dict[str, Any]) -> dict[str, Any]:
        try:
            r = await self.http.request(method, url, json=body)
        except httpx.TransportError as exc:
            raise ControlError(503, f"{url.split('/')[2]} is unreachable") from exc
        try:
            payload = r.json()
        except ValueError:
            payload = {"detail": r.text}
        if r.status_code >= 400:
            detail = payload.get("detail") if isinstance(payload, dict) else payload
            raise ControlError(
                r.status_code, json.dumps(detail) if not isinstance(detail, str) else detail
            )
        return payload

    async def set_mode(self, mode: int) -> dict[str, Any]:
        return await self._call("PUT", f"{self.ep.client_api}/mode", {"mode": mode})

    async def set_model(self, mode_tag: str, attacker: str, algo: str | None) -> dict[str, Any]:
        body: dict[str, Any] = {"mode_tag": mode_tag, "attacker": attacker}
        if algo is not None:
            body["algo"] = algo
        return await self._call("POST", f"{self.ep.observer_api}/model", body)

    async def set_source(self, body: dict[str, Any]) -> dict[str, Any]:
        return await self._call("POST", f"{self.ep.observer_api}/source", body)
