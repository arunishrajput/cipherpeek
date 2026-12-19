"""Tasks 5.3–5.4: the replay source (label-free playlists, virtual clock), source switching, and
the model/source HTTP API, through the same pipeline as live capture."""

import asyncio
import contextlib
import json
import socket
import time
from collections.abc import AsyncIterator
from pathlib import Path

import click
import httpx
import numpy as np
import pytest
import uvicorn
from inference_fakes import RF, FakeSource, Registry, build_registry, obs_cfg
from pydantic import ValidationError
from typer.testing import CliRunner

from cipherpeek.cli import app as cli_app
from cipherpeek.common import index
from cipherpeek.common.schema import PacketEvent
from cipherpeek.common.tracestore import read_trace
from cipherpeek.observer.api import create_observer_app, playlist_file
from cipherpeek.observer.config import ObserverConfig
from cipherpeek.observer.replay import (
    PLAYLIST_VERSION,
    Playlist,
    ReplaySource,
    load_playlist,
    write_playlist,
)
from cipherpeek.observer.service import ObserverService, SourceConflict


@pytest.fixture(scope="module")
def setup(tmp_path_factory: pytest.TempPathFactory) -> tuple[ObserverConfig, Registry]:
    tmp = tmp_path_factory.mktemp("replay")
    cfg = obs_cfg(tmp)
    return cfg, build_registry(tmp, cfg)


def items(reg: Registry, n: int = 3) -> list[str]:
    recs = [r for r in reg.records if r.kind == "monitored"][:n]
    return [str(index.trace_file(reg.data, r).relative_to(reg.data)) for r in recs]


def playlist(paths: list[str]) -> Playlist:
    return Playlist(playlist_version=PLAYLIST_VERSION, items=tuple(paths))


def drain(q) -> list[dict]:
    return [json.loads(q.get_nowait()) for _ in range(q.qsize())]


async def wait_for(pred, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while not pred():
        assert time.monotonic() < deadline, "timed out"
        await asyncio.sleep(0.01)


# --- playlists -----------------------------------------------------------------------------------


def test_playlists_hold_safe_trace_paths_only(tmp_path: Path) -> None:
    ok = "traces/home-wifi/m0/r01/abc123.parquet"
    pl = write_playlist(tmp_path / "p.json", [ok])
    assert load_playlist(tmp_path / "p.json") == pl
    for bad in (
        "quarantine/home-wifi/m0/r01/abc.parquet",  # rejected traces are never replayed
        "../traces/home-wifi/m0/r01/abc.parquet",
        "/abs/traces/a/b/c.parquet",
        "traces/home-wifi/m0/abc.parquet",
        "traces/home-wifi/m0/r01/abc.csv",
    ):
        with pytest.raises(ValidationError):
            playlist([bad])
    with pytest.raises(ValidationError):
        playlist([])
    with pytest.raises(ValidationError):  # nothing but trace paths: no labels
        Playlist.model_validate({"playlist_version": 1, "items": [ok], "labels": ["x"]})


def test_api_playlist_names_stay_inside_the_playlist_dir(tmp_path: Path) -> None:
    assert playlist_file(tmp_path, "act1") == tmp_path / "act1.json"
    assert playlist_file(tmp_path, "act1.json") == tmp_path / "act1.json"
    for bad in ("../x", "a/b", "", ".hidden", "x" * 80):
        with pytest.raises(ValueError):
            playlist_file(tmp_path, bad)


# --- the replay source -------------------------------------------------------------------------


async def test_virtual_clock_and_spacing(setup) -> None:
    cfg, reg = setup
    paths = items(reg, 2)
    traces = [read_trace(reg.data / p) for p in paths]
    seen_ids = []
    src = ReplaySource(reg.data, playlist(paths), 100.0, False, 1.5, seen_ids.append)
    await src.start()
    got: list[PacketEvent] = []
    async for e in src:
        assert src.now() <= e.t  # never ahead of the packet being emitted
        got.append(e)
    a, b = traces
    assert [e.t for e in got[: len(a)]] == pytest.approx(a["t"].tolist())
    second = np.array([e.t for e in got[len(a) :]])
    assert second[0] == pytest.approx(a["t"][-1] + 1.5)  # gap_s before each later trace
    assert second - second[0] == pytest.approx(b["t"].tolist())
    assert [(e.direction, e.length) for e in got] == [
        (int(d), int(n))
        for tr in traces
        for d, n in zip(tr["direction"], tr["length"], strict=True)
    ]
    assert [i.trace_id for i in seen_ids] == [Path(p).stem for p in paths]
    assert src.finished and src.stats.traces_played == 2
    t_end = src.now()
    await asyncio.sleep(0.02)
    assert src.now() > t_end  # after the last packet the clock runs freely (closes the segment)


async def test_real_time_pacing(setup) -> None:
    _, reg = setup
    p = items(reg, 1)
    tr = read_trace(reg.data / p[0])
    src = ReplaySource(reg.data, playlist(p), 1.0, False, 1.5)
    await src.start()
    t0 = time.monotonic()
    n = sum([1 async for _ in src])
    assert n == len(tr)
    assert time.monotonic() - t0 >= tr["t"][-1] * 0.95  # takes the trace's own duration


async def test_missing_trace_files_are_refused_up_front(setup) -> None:
    _, reg = setup
    with pytest.raises(FileNotFoundError):
        ReplaySource(reg.data, playlist(["traces/x/m0/r01/nope.parquet"]), 1.0, False, 1.5)
    with pytest.raises(ValueError):
        ReplaySource(reg.data, playlist(items(reg, 1)), 0.0, False, 1.5)


# --- replay through the pipeline -----------------------------------------------------------------


async def test_host_only_replay_cuts_each_trace_and_predicts_like_live(setup) -> None:
    cfg, reg = setup
    svc = ObserverService(cfg, capture=False, bank=reg.bank())
    assert svc.active == "replay" and svc.healthy and svc.idle_s() is None
    await svc.start()
    q = svc.broadcaster.subscribe()
    paths = items(reg, 3)
    replay = svc.make_replay(playlist(paths), speed=200)
    await svc.set_source("replay", replay)
    await wait_for(lambda: replay.finished and svc.predictions["final"] == 3)
    await svc.close()
    msgs = drain(q)
    assert {m["source"] for m in msgs} == {"replay"}
    ends = [m for m in msgs if m["type"] == "segment_end"]
    traces = [read_trace(reg.data / p) for p in paths]
    assert [m["n_packets"] for m in ends] == [len(t) for t in traces]
    assert all(m["kept"] and m["end_reason"] == "gap" for m in ends)
    finals = [m for m in msgs if m["type"] == "prediction" and m["stage"] == "final"]
    pair = svc.bank.pairs[RF]
    for m, tr in zip(finals, traces, strict=True):
        want = pair.final.predict(tr)  # the same trace, offline
        assert m["top3"] == want["top3"] and m["unknown"] == want["unknown"]
    kinds = [m["type"] for m in msgs]
    assert kinds[0] == "source" and kinds.count("replay_item") == 3
    # each item is announced after the previous trace's segment ended, right before its own start
    flow = [k for k in kinds if k in ("replay_item", "segment_start", "segment_end")]
    assert flow == ["replay_item", "segment_start", "segment_end"] * 3
    early = [m for m in msgs if m["type"] == "prediction" and m["stage"] == "early"]
    assert len(early) == 3 and all(m["n_packets"] == 50 for m in early)


async def test_source_switching_keeps_ids_and_labels(setup) -> None:
    cfg, reg = setup
    live = FakeSource()
    svc = ObserverService(cfg, live, bank=reg.bank())
    await svc.start()
    q = svc.broadcaster.subscribe()
    tr = read_trace(reg.data / items(reg, 1)[0])
    now = time.time()
    for t, d, n in zip(tr["t"][:60], tr["direction"][:60], tr["length"][:60], strict=True):
        svc.on_event(PacketEvent(now + float(t), int(d), int(n)))
    replay = svc.make_replay(playlist(items(reg, 1)), speed=500)
    await svc.set_source("replay", replay)
    await live.queue.put(PacketEvent(time.time(), 1, 100))  # live packet while replaying
    await wait_for(lambda: replay.finished and svc.predictions["final"] == 2)
    assert svc.live_ignored == 1
    await svc.set_source("live")
    await svc.close()
    msgs = drain(q)
    ends = [(m["seg_id"], m["source"], m["end_reason"]) for m in msgs if m["type"] == "segment_end"]
    assert ends == [(0, "live", "eof"), (1, "replay", "gap")]  # ids continue across the switch
    assert [m["kind"] for m in msgs if m["type"] == "source"] == ["replay", "live"]
    assert msgs[-1] == {**msgs[-1], "type": "source", "source": "live"}


async def test_switch_conflicts(setup) -> None:
    cfg, reg = setup
    svc = ObserverService(cfg, FakeSource())
    svc.recorder.arm("t1", "traces/utest/m0/r01/t1.parquet", 30, time.time())
    with pytest.raises(SourceConflict):  # never replay into an armed recording
        await svc.set_source("replay", svc.make_replay(playlist(items(reg, 1))))
    host = ObserverService(cfg, capture=False)
    with pytest.raises(SourceConflict):
        await host.set_source("live")
    with pytest.raises(ValueError):
        svc.make_replay(playlist(items(reg, 1)), speed=cfg.replay.max_speed * 2)
    with pytest.raises(ValueError):
        svc.make_replay(playlist(items(reg, 1)), gap_s=cfg.segmenter.idle_gap_s)


# --- HTTP API ------------------------------------------------------------------------------------


@contextlib.asynccontextmanager
async def running(svc: ObserverService) -> AsyncIterator[str]:
    await svc.start()
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    server = uvicorn.Server(
        uvicorn.Config(create_observer_app(svc), log_level="warning", lifespan="off")
    )
    task = asyncio.create_task(server.serve(sockets=[sock]))
    while not server.started:
        await asyncio.sleep(0.01)
    try:
        yield f"http://127.0.0.1:{sock.getsockname()[1]}"
    finally:
        server.should_exit = True
        await task
        await svc.close()


async def test_model_and_source_endpoints(setup) -> None:
    cfg, reg = setup
    write_playlist(cfg.replay.playlist_dir / "act1.json", items(reg, 2))
    svc = ObserverService(cfg, FakeSource(), bank=reg.bank())
    async with running(svc) as base, httpx.AsyncClient() as http:
        models = (await http.get(f"{base}/models")).json()
        assert models["active"] == RF.as_dict() and len(models["models"]) == 2
        r = await http.post(
            f"{base}/model", json={"mode_tag": "m0", "attacker": "baseline", "algo": "xgb"}
        )
        assert r.status_code == 200 and r.json()["algo"] == "xgb"
        assert (await http.get(f"{base}/status")).json()["model"]["algo"] == "xgb"
        r = await http.post(f"{base}/model", json={"mode_tag": "m2-x", "attacker": "aware"})
        assert r.status_code == 404

        for body, code in (
            ({"kind": "replay"}, 422),
            ({"kind": "replay", "playlist": "act1", "items": items(reg, 1)}, 422),
            ({"kind": "replay", "playlist": "../etc"}, 422),
            ({"kind": "replay", "playlist": "nope"}, 404),
            ({"kind": "replay", "items": ["quarantine/a/b/c/d.parquet"]}, 422),
            ({"kind": "replay", "playlist": "act1", "speed": 1e9}, 422),
            ({"kind": "live", "playlist": "act1"}, 422),
        ):
            assert (await http.post(f"{base}/source", json=body)).status_code == code, body
        r = await http.post(
            f"{base}/source", json={"kind": "replay", "playlist": "act1", "speed": 50}
        )
        assert r.status_code == 200 and r.json()["kind"] == "replay"
        assert r.json()["replay"]["n_items"] == 2
        st = (await http.get(f"{base}/status")).json()
        assert st["source"] == "replay" and st["capturing"] is True  # capture keeps running
        assert (await http.get(f"{base}/health")).json()["source"] == "replay"
        arm = await http.post(
            f"{base}/record/arm",
            json={"trace_id": "a1", "rel_path": "traces/u/m0/r01/a1.parquet", "timeout_s": 5},
        )
        assert arm.status_code == 409  # never record a replay
        r = await http.post(f"{base}/source", json={"kind": "live"})
        assert r.status_code == 200 and (await http.get(f"{base}/source")).json()["kind"] == "live"


async def test_models_endpoint_without_models(setup) -> None:
    cfg, _ = setup
    async with running(ObserverService(cfg, FakeSource())) as base, httpx.AsyncClient() as http:
        assert (await http.get(f"{base}/models")).json()["models"] == []
        r = await http.post(f"{base}/model", json={"mode_tag": "m0", "attacker": "baseline"})
        assert r.status_code == 409


def test_serve_cli_validates_its_options() -> None:
    runner = CliRunner()
    res = runner.invoke(cli_app, ["observer", "serve", "--source", "bogus"])
    assert res.exit_code != 0
    res = runner.invoke(cli_app, ["observer", "serve", "--playlist", "x.json"])
    # on GitHub Actions rich forces colours, whose codes would split the text
    assert res.exit_code != 0 and "--source replay" in click.unstyle(res.output)
