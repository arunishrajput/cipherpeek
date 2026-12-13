"""Task 2.6: the observer pipeline (segmenter -> recorder + WebSocket) and its API, driven by a fake
capture source, a real uvicorn server on an ephemeral port and a real WebSocket client."""

import asyncio
import contextlib
import json
import socket
import time
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import uvicorn
import websockets

from cipherpeek.capture import CaptureStats
from cipherpeek.common.schema import IN, OUT, PacketEvent
from cipherpeek.common.tracestore import read_trace
from cipherpeek.observer.api import create_observer_app
from cipherpeek.observer.config import ObserverConfig, load_observer_config
from cipherpeek.observer.recorder import DONE, TIMEOUT, RecordConflict
from cipherpeek.observer.service import ObserverService

BASE = load_observer_config()


class FakeSource:
    def __init__(self) -> None:
        self.stats = CaptureStats()
        self.capturing = False
        self.failed = False
        self.iface: str | None = None
        self.started_at: float | None = None
        self.queue: asyncio.Queue[PacketEvent | None] = asyncio.Queue()

    async def start(self) -> None:
        self.capturing, self.iface, self.started_at = True, "fake0", time.time()

    async def close(self) -> None:
        self.capturing = False

    async def _iter(self) -> AsyncIterator[PacketEvent]:
        while (e := await self.queue.get()) is not None:
            self.stats.last_packet_t = e.t
            yield e

    def __aiter__(self) -> AsyncIterator[PacketEvent]:
        return self._iter()


def cfg_for(tmp_path: Path, **segmenter: object) -> ObserverConfig:
    seg = BASE.segmenter.model_copy(
        update={"idle_gap_s": 1.0, "max_trace_s": 10.0, "max_packets": 100, "min_packets": 5}
        | segmenter
    )
    svc = BASE.service.model_copy(update={"data_dir": tmp_path, "tick_lag_s": 0.0})
    return BASE.model_copy(update={"segmenter": seg, "service": svc})


def load(t0: float, n: int, step: float = 0.01) -> list[PacketEvent]:
    return [PacketEvent(t0 + i * step, OUT if i % 4 == 0 else IN, 60 + i) for i in range(n)]


REL = "traces/utest/m0/r01/{}.parquet"


async def test_armed_recording_writes_the_next_kept_segment(tmp_path: Path) -> None:
    svc = ObserverService(cfg_for(tmp_path), FakeSource())
    now = time.time()
    svc.recorder.arm("t1", REL.format("t1"), 30, now)
    for e in load(now + 0.1, 3):  # too short: skipped, stays armed
        svc.on_event(e)
    svc.tick(now + 2.0)
    assert svc.recorder.get("t1").state == "armed"
    assert svc.recorder.get("t1").skipped_short == 1
    events = load(now + 3.0, 40)
    for e in events:
        svc.on_event(e)
    svc.tick(now + 5.0)
    await svc.recorder.close()  # wait for the background write
    rec = svc.recorder.get("t1")
    assert rec.state == DONE, rec
    assert rec.n_packets == 40 and rec.end_reason == "gap" and rec.cap_hit is False
    assert rec.bytes_out + rec.bytes_in == sum(e.length for e in events)
    assert rec.segmenter_version == svc.segmenter.version
    trace = read_trace(tmp_path / REL.format("t1"))
    assert len(trace) == 40 and trace["t"][0] == 0.0
    assert svc.recorder.active is None


async def test_segment_started_before_arming_is_not_recorded(tmp_path: Path) -> None:
    svc = ObserverService(cfg_for(tmp_path), FakeSource())
    now = time.time()
    for e in load(now - 0.5, 10):  # a load already in progress
        svc.on_event(e)
    svc.recorder.arm("t2", REL.format("t2"), 30, now)
    for e in load(now - 0.4 + 0.1, 20):  # continues it, no gap
        svc.on_event(e)
    svc.tick(now + 3.0)
    assert svc.recorder.get("t2").state == "armed"
    for e in load(now + 4.0, 10):
        svc.on_event(e)
    svc.tick(now + 6.0)
    await svc.recorder.close()
    assert svc.recorder.get("t2").state == DONE
    assert len(read_trace(tmp_path / REL.format("t2"))) == 10


async def test_recording_times_out_without_traffic(tmp_path: Path) -> None:
    svc = ObserverService(cfg_for(tmp_path), FakeSource())
    now = time.time()
    svc.recorder.arm("t3", REL.format("t3"), 1.0, now)
    svc.tick(now + 0.5)
    assert svc.recorder.get("t3").state == "armed"
    svc.tick(now + 1.0)
    assert svc.recorder.get("t3").state == TIMEOUT
    assert svc.recorder.active is None
    assert not (tmp_path / REL.format("t3")).exists()


async def test_arm_validation_and_conflicts(tmp_path: Path) -> None:
    svc = ObserverService(cfg_for(tmp_path), FakeSource())
    now = time.time()
    with pytest.raises(ValueError):
        svc.recorder.arm("t4", REL.format("other"), 10, now)  # path must end in <trace_id>
    with pytest.raises(ValueError):
        svc.recorder.arm("t4", "traces/../m0/r01/t4.parquet", 10, now)
    with pytest.raises(ValueError):
        svc.recorder.arm("t4", REL.format("t4"), 10_000, now)
    svc.recorder.arm("t4", REL.format("t4"), 10, now)
    with pytest.raises(RecordConflict):
        svc.recorder.arm("t5", REL.format("t5"), 10, now)  # one at a time
    svc.recorder.on_tick(now + 11)
    with pytest.raises(RecordConflict):
        svc.recorder.arm("t4", REL.format("t4"), 10, now)  # trace ids are single-use
    (tmp_path / REL.format("t6")).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / REL.format("t6")).write_bytes(b"x")
    with pytest.raises(RecordConflict):
        svc.recorder.arm("t6", REL.format("t6"), 10, now)  # never overwrite


async def test_websocket_order_packets_and_segment_boundaries(tmp_path: Path) -> None:
    svc = ObserverService(cfg_for(tmp_path, max_packets=8, min_packets=1), FakeSource())
    q = svc.broadcaster.subscribe()
    first = load(100.0, 10)  # 8 recorded (cap), 2 ignored
    second = load(102.0, 3)  # after a gap
    for e in first + second:
        svc.on_event(e)
    svc.broadcaster.flush()
    msgs = [json.loads(q.get_nowait()) for _ in range(q.qsize())]
    kinds = [m["type"] for m in msgs]
    assert kinds == [
        "segment_start",
        "packets",
        "segment_end",
        "packets",
        "segment_start",
        "packets",
    ]
    assert all(m["source"] == "live" for m in msgs)
    assert len(msgs[1]["events"]) == 8 and msgs[2]["cap_hit"] is True
    assert msgs[2]["end_reason"] == "max_packets" and msgs[2]["n_packets"] == 8
    assert len(msgs[3]["events"]) == 2  # after the cap, before the gap
    assert msgs[5]["events"][0] == [102.0, OUT, 60]
    for m in msgs:
        if m["type"] == "packets":
            assert all(len(ev) == 3 for ev in m["events"])


# --- the HTTP/WS API on a real server ----------------------------------------------------------


@contextlib.asynccontextmanager
async def running(tmp_path: Path) -> AsyncIterator[tuple[ObserverService, FakeSource, str]]:
    source = FakeSource()
    svc = ObserverService(cfg_for(tmp_path), source)
    await svc.start()
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(create_observer_app(svc), log_level="warning", lifespan="off")
    )
    task = asyncio.create_task(server.serve(sockets=[sock]))
    while not server.started:
        await asyncio.sleep(0.01)
    try:
        yield svc, source, f"127.0.0.1:{port}"
    finally:
        server.should_exit = True
        await task
        await svc.close()


async def test_http_endpoints(tmp_path: Path) -> None:
    async with running(tmp_path) as (svc, source, addr), httpx.AsyncClient() as http:
        base = f"http://{addr}"
        assert (await http.get(f"{base}/health")).status_code == 200
        status = (await http.get(f"{base}/status")).json()
        assert status["capturing"] is True and status["source"] == "live"
        assert status["segmenter"]["version"] == svc.segmenter.version
        idle = (await http.get(f"{base}/idle")).json()
        assert idle["idle_s"] >= 0
        assert (await http.get(f"{base}/record/nope")).status_code == 404
        bad = await http.post(
            f"{base}/record/arm", json={"trace_id": "a", "rel_path": "x", "timeout_s": 5}
        )
        assert bad.status_code == 422
        ok = await http.post(
            f"{base}/record/arm",
            json={"trace_id": "a1", "rel_path": REL.format("a1"), "timeout_s": 5},
        )
        assert ok.status_code == 200 and ok.json()["state"] == "armed"
        again = await http.post(
            f"{base}/record/arm",
            json={"trace_id": "a2", "rel_path": REL.format("a2"), "timeout_s": 5},
        )
        assert again.status_code == 409
        assert (await http.get(f"{base}/record/a1")).json()["state"] == "armed"
        await source.close()  # capture gone -> unhealthy
        assert (await http.get(f"{base}/health")).status_code == 503


async def test_websocket_stream(tmp_path: Path) -> None:
    async with running(tmp_path) as (svc, source, addr):
        async with websockets.connect(f"ws://{addr}/ws/events") as ws:
            hello = json.loads(await ws.recv())
            assert hello == {
                "type": "hello",
                "source": "live",
                "segmenter_version": svc.segmenter.version,
                "model": None,
            }
            while svc.broadcaster.n_clients == 0:
                await asyncio.sleep(0.01)
            now = time.time()
            for e in load(now, 6):
                await source.queue.put(e)
            got: list[dict] = []
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and not any(m["type"] == "segment_end" for m in got):
                got.append(json.loads(await asyncio.wait_for(ws.recv(), 5)))
            kinds = [m["type"] for m in got]
            assert kinds[0] == "segment_start" and kinds[-1] == "segment_end"
            assert sum(len(m["events"]) for m in got if m["type"] == "packets") == 6
        for _ in range(100):
            if svc.broadcaster.n_clients == 0:
                break
            await asyncio.sleep(0.01)
        assert svc.broadcaster.n_clients == 0  # disconnect cleans up


async def test_capture_death_is_fatal(tmp_path: Path) -> None:
    source = FakeSource()
    svc = ObserverService(cfg_for(tmp_path), source)
    await svc.start()
    assert svc.healthy
    source.failed, source.capturing = True, False
    await source.queue.put(None)  # the capture's event stream ends unexpectedly
    assert await asyncio.wait_for(svc.fatal, 2) == "capture ended"
    assert not svc.healthy
    await svc.close()
