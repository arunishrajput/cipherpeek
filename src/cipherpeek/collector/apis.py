"""Thin HTTP clients for the observer (:7002), tunnel client (:7001) and exit stats (:7003) APIs
(ARCHITECTURE §6.4–§6.5, §10).

The collector talks to the observer only through these calls: wait for quiet, arm a recording
with an opaque trace id and a label-free path, read the result. No label ever crosses (THREAT_MODEL
§5.6).
"""

import socket
import time
from typing import Any

import httpx

from cipherpeek.collector.config import Endpoints

FINAL_STATES = ("done", "timeout", "error")
TUNNEL_COUNTERS = (
    *(f"{d}_{k}" for d in ("up", "down") for k in ("real", "wire")),
    *(f"{d}_{k}" for d in ("up", "down") for k in ("pad", "dummy")),  # P7: padding, PAD frames
)


def reachable(host: str, port: int, timeout_s: float) -> bool:
    """Can this Mac open a TCP connection to host:port? (P9 outage check: no request is sent.)"""
    try:
        with socket.create_connection((host, port), timeout=timeout_s):
            return True
    except OSError:
        return False


def wait_online(host: str, port: int, timeout_s: float, poll_s: float, max_s: float) -> None:
    """Wait until `host` is reachable again; InfraError after `max_s` (the run then stops)."""
    deadline = time.monotonic() + max_s
    while not reachable(host, port, timeout_s):
        if time.monotonic() >= deadline:
            raise InfraError(f"no internet for {max_s:.0f}s (this Mac can't reach the sites)")
        time.sleep(poll_s)


class InfraError(RuntimeError):
    """The stack (tunnel, observer) is not usable right now; not the site's fault."""


class ArmConflict(InfraError):
    pass


class ModeMismatch(InfraError):
    """The tunnel is not (or not yet) in the run's mode, e.g. after a restart: re-apply it."""


class Apis:
    def __init__(self, endpoints: Endpoints) -> None:
        self.observer = endpoints.observer_api.rstrip("/")
        self.client = endpoints.client_api.rstrip("/")
        self.exit = endpoints.exit_api.rstrip("/")
        self.http = httpx.Client(timeout=endpoints.http_timeout_s)

    def close(self) -> None:
        self.http.close()

    def _get(self, url: str) -> dict[str, Any]:
        try:
            r = self.http.get(url)
            r.raise_for_status()
            return r.json()
        except httpx.HTTPError as exc:
            raise InfraError(f"GET {url}: {exc}") from exc

    # --- health -----------------------------------------------------------------------------------

    def healthy(self) -> tuple[bool, str]:
        """(ok, what is wrong): the tunnel must be connected and the observer capturing."""
        try:
            tunnel = self.http.get(f"{self.client}/health").status_code == 200
            observer = self.http.get(f"{self.observer}/health").status_code == 200
        except httpx.HTTPError as exc:
            return False, f"API unreachable ({type(exc).__name__})"
        if not tunnel:
            return False, "tunnel not connected"
        if not observer:
            return False, "observer not capturing"
        return True, ""

    def wait_healthy(self, max_wait_s: float, poll_s: float) -> None:
        deadline = time.monotonic() + max_wait_s
        while True:
            ok, why = self.healthy()
            if ok:
                return
            if time.monotonic() >= deadline:
                raise InfraError(f"stack unhealthy for {max_wait_s:.0f}s: {why}")
            time.sleep(poll_s)

    # --- observer ---------------------------------------------------------------------------------

    def observer_status(self) -> dict[str, Any]:
        return self._get(f"{self.observer}/status")

    def idle_s(self) -> float:
        return float(self._get(f"{self.observer}/idle")["idle_s"])

    def wait_idle(
        self, min_idle_s: float, drain_s: float, max_wait_s: float, poll_s: float
    ) -> None:
        """Silent for `min_idle_s`, confirmed by a second reading one drain margin later (/idle
        counts only packets already parsed; ARCHITECTURE §10)."""
        deadline = time.monotonic() + max_wait_s
        while time.monotonic() < deadline:
            first = self.idle_s()
            if first >= min_idle_s:
                time.sleep(drain_s)
                if self.idle_s() >= first + drain_s * 0.8:
                    return
            time.sleep(poll_s)
        raise InfraError(f"tunnel not idle for {min_idle_s:.2f}s within {max_wait_s:.0f}s")

    def arm(self, trace_id: str, rel_path: str, timeout_s: float) -> dict[str, Any]:
        body = {"trace_id": trace_id, "rel_path": rel_path, "timeout_s": timeout_s}
        try:
            r = self.http.post(f"{self.observer}/record/arm", json=body)
        except httpx.HTTPError as exc:
            raise InfraError(f"arm: {exc}") from exc
        if r.status_code == 409:
            raise ArmConflict(r.json().get("detail", "conflict"))
        if r.status_code != 200:
            raise InfraError(f"arm: HTTP {r.status_code} {r.text[:200]}")
        return r.json()

    def record(self, trace_id: str) -> dict[str, Any]:
        return self._get(f"{self.observer}/record/{trace_id}")

    def wait_record(self, trace_id: str, max_wait_s: float, poll_s: float) -> dict[str, Any]:
        deadline = time.monotonic() + max_wait_s
        rec = self.record(trace_id)
        while rec["state"] not in FINAL_STATES and time.monotonic() < deadline:
            time.sleep(poll_s)
            rec = self.record(trace_id)
        return rec

    def models(self) -> dict[str, Any]:
        return self._get(f"{self.observer}/models")

    def set_model(self, mode_tag: str, attacker: str, algo: str) -> dict[str, Any]:
        """Hot-swap the observer's active model pair (it applies from the next segment)."""
        body = {"mode_tag": mode_tag, "attacker": attacker, "algo": algo}
        try:
            r = self.http.post(f"{self.observer}/model", json=body)
        except httpx.HTTPError as exc:
            raise InfraError(f"POST /model: {exc}") from exc
        if r.status_code != 200:
            raise InfraError(f"POST /model: HTTP {r.status_code} {r.text[:200]}")
        return r.json()

    def wait_no_active_recording(self, max_wait_s: float, poll_s: float) -> None:
        """A previous run may have left a recording armed (e.g. after a crash): let it expire."""
        deadline = time.monotonic() + max_wait_s
        while self.observer_status().get("recording") and time.monotonic() < deadline:
            time.sleep(poll_s)

    # --- tunnel client ----------------------------------------------------------------------------

    def client_status(self) -> dict[str, Any]:
        return self._get(f"{self.client}/status")

    def set_mode(self, mode: int, config_id: str | None = None) -> dict[str, Any]:
        """Switch both tunnel ends (returns once the exit has acknowledged). `config_id` picks a
        variant of the mode (a Mode 2 operating point); None = the mode's default."""
        body: dict[str, Any] = {"mode": mode}
        if config_id is not None:
            body["config_id"] = config_id
        try:
            r = self.http.put(f"{self.client}/mode", json=body)
        except httpx.HTTPError as exc:
            raise InfraError(f"PUT /mode: {exc}") from exc
        if r.status_code != 200:
            raise InfraError(f"PUT /mode: HTTP {r.status_code} {r.text[:200]}")
        return r.json()

    def exit_stats(self) -> dict[str, Any]:
        return self._get(f"{self.exit}/stats")


def shaping_delay_ms(client_counters: dict[str, Any], exit_counters: dict[str, Any]) -> float:
    """The delay both ends' shapers have added so far: each holds back only what it sends."""
    return float(client_counters["up_delay_ms"]) + float(exit_counters["down_delay_ms"])


def shaping_held(client_counters: dict[str, Any], exit_counters: dict[str, Any]) -> int:
    """How many frames both ends' shapers have held back so far (P9; 0 before Mode 2)."""
    return int(client_counters.get("up_held", 0)) + int(exit_counters.get("down_held", 0))


def mode2_view(client: dict[str, Any], exit_: dict[str, Any]) -> dict[str, Any] | None:
    """Mode 2 only: the current page load as each end plays it (template, routing, cells by kind,
    max hold), operator-side. None outside Mode 2."""
    c = client.get("mode2")
    if not c:
        return None
    sessions = exit_.get("mode2") or []
    return {
        "point": c["point"],
        "client": c["current"],
        "exit": sessions[0]["current"] if len(sessions) == 1 else None,
    }


def snapshot(apis: Apis) -> dict[str, Any]:
    """Counters read before and after a visit: tunnel bytes, reconnects, capture drops."""
    c = apis.client_status()
    o = apis.observer_status()
    e = apis.exit_stats()
    return {
        "mode": c["mode"],
        "mode_tag": c["mode_tag"],
        "synced": c["synced"],
        "delay_ms": shaping_delay_ms(c["counters"], e["counters"]),
        "held": shaping_held(c["counters"], e["counters"]),
        "mode2": mode2_view(c, e),
        "connects": c["tunnel"]["connects"],
        "counters": {k: c["counters"][k] for k in TUNNEL_COUNTERS},
        "queue_drops": o["capture"]["queue_drops"],
    }


def counter_delta(before: dict[str, Any], after: dict[str, Any]) -> dict[str, int]:
    return {k: after["counters"][k] - before["counters"][k] for k in TUNNEL_COUNTERS}
