"""Task 1.10: the tunnel survives a browser vanishing mid-download and an exit restart."""

import hashlib
import threading
from types import ModuleType

import httpx
from stackutil import (
    ORIGIN,
    client_status,
    compose,
    exit_stats,
    socks_client,
    tunnel_connections,
    tunnel_up,
    wait_for,
)

MIB = 1024 * 1024


def active_streams() -> tuple[int, int]:
    return client_status()["streams"]["active"], exit_stats()["streams"]["active"]


def test_client_disconnect_mid_stream_frees_both_ends() -> None:
    wait_for(lambda: active_streams() == (0, 0), 15, "idle tunnel before the test")
    with socks_client() as http, http.stream("GET", f"{ORIGIN}/slow/50m.bin") as r:
        got = 0
        for chunk in r.iter_bytes():
            got += len(chunk)
            if got >= MIB:
                break
        assert active_streams() == (1, 1)  # mid-download: one stream on each end
    # Leaving the blocks drops the connection mid-body, like a closed browser tab.
    wait_for(lambda: active_streams() == (0, 0), 15, "both ends to free the stream")
    with socks_client() as http:
        assert http.get(f"{ORIGIN}/health").text == "ok"
    assert tunnel_connections() == 1


def test_exit_restart_client_reconnects(origin: ModuleType) -> None:
    connects_before = client_status()["tunnel"]["connects"]
    outcome: list[BaseException | None] = []

    def download() -> None:
        try:
            with socks_client() as http, http.stream("GET", f"{ORIGIN}/slow/50m.bin") as r:
                for _ in r.iter_bytes():
                    pass
        except httpx.HTTPError as exc:
            outcome.append(exc)
        else:
            outcome.append(None)

    worker = threading.Thread(target=download)
    worker.start()
    wait_for(lambda: exit_stats()["streams"]["active"] >= 1, 15, "a download in flight")
    compose("restart", "exit", timeout=90)
    worker.join(60)
    assert not worker.is_alive(), "the in-flight download hung instead of failing"
    assert outcome and isinstance(outcome[0], httpx.HTTPError), outcome  # failed cleanly

    wait_for(tunnel_up, 60, "the client to reconnect")
    assert client_status()["tunnel"]["connects"] == connects_before + 1
    assert tunnel_connections() == 1
    with socks_client() as http:
        body = http.get(f"{ORIGIN}/files/1m.bin").raise_for_status().content
    assert hashlib.sha256(body).hexdigest() == origin.sha256_of("1m.bin", MIB)
