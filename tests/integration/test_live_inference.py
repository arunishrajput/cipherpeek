"""Task 5.8 (integration, the real stack): a live segment produces early + final predictions
labelled `source: live`; a model hot swap applies from the next segment; replay inside the observer
container streams `source: replay` predictions, recording is refused meanwhile, and the observer
goes back to live capture afterwards."""

from collections.abc import Iterator

import httpx
import pytest
from stackutil import (
    DATA_DIR,
    OBS,
    OBSERVER_API,
    ORIGIN,
    record_ws,
    socks_client,
    wait_for,
    wait_observer_idle,
)

GAP = OBS.segmenter.idle_gap_s


def api(method: str, path: str, **kw) -> httpx.Response:
    return httpx.request(method, f"{OBSERVER_API}{path}", timeout=10, **kw)


@pytest.fixture
def models() -> dict:
    m = api("GET", "/models").json()
    if m["active"] is None:
        pytest.skip("no models loaded in the observer (cipherpeek train, then make up)")
    return m


@pytest.fixture
def live_again() -> Iterator[None]:
    yield
    api("POST", "/source", json={"kind": "live"})


def active_ids(models: dict, algo: str | None = None) -> dict[str, str]:
    algo = algo or models["active"]["algo"]
    row = next(r for r in models["models"] if r["algo"] == algo and r["loaded"])
    return {"early": row["early"]["model_id"], "final": row["final"]["model_id"]}


def predictions(msgs: list[dict], source: str) -> list[dict]:
    return [m for m in msgs if m["type"] == "prediction" and m["source"] == source]


def one_download() -> list[dict]:
    """One ~1 MiB download from the test origin (one kept segment); every WS message until its
    final prediction."""
    wait_observer_idle(GAP + 0.5)
    with record_ws() as ws, socks_client() as http:
        http.get(f"{ORIGIN}/files/1m.bin").raise_for_status()
        wait_for(
            lambda: any(m.get("stage") == "final" for m in predictions(ws.messages(), "live")),
            GAP + 10,
            "a final live prediction",
        )
    return ws.messages()


def test_a_live_segment_produces_early_and_final_predictions(models: dict) -> None:
    msgs = one_download()
    seg = next(m for m in msgs if m["type"] == "segment_start")["seg_id"]
    preds = {m["stage"]: m for m in predictions(msgs, "live") if m["seg_id"] == seg}
    assert set(preds) == {"early", "final"}
    ids = active_ids(models)
    for stage, m in preds.items():
        assert m["model_id"] == ids[stage]
        assert len(m["top3"]) == 3 and isinstance(m["unknown"], bool)
        assert 0 <= m["latency_ms"] < 10_000
    assert preds["early"]["n_packets"] == 50
    end = next(m for m in msgs if m["type"] == "segment_end" and m["seg_id"] == seg)
    assert end["kept"] and preds["final"]["n_packets"] == end["n_packets"]
    assert preds["final"]["cutoff_lag_ms"] >= 0


def test_hot_swap_applies_from_the_next_segment(models: dict) -> None:
    algos = [r["algo"] for r in models["models"] if r["loaded"] and r["mode_tag"] == "m0"]
    if len(algos) < 2:
        pytest.skip("needs two loaded m0 algorithms")
    before = models["active"]
    other = next(a for a in algos if a != before["algo"])
    try:
        r = api("POST", "/model", json={"mode_tag": "m0", "attacker": "baseline", "algo": other})
        assert r.status_code == 200
        msgs = one_download()
        final = next(m for m in predictions(msgs, "live") if m["stage"] == "final")
        assert final["model_id"] == active_ids(models, other)["final"] and final["algo"] == other
    finally:
        api("POST", "/model", json=before)
    assert api("GET", "/models").json()["active"] == before


def test_replay_in_the_container_streams_replay_predictions(models: dict, live_again) -> None:
    traces = sorted((DATA_DIR / "traces" / "home-wifi" / "m0").glob("r01/*.parquet"))
    if not traces:
        pytest.skip("no m0 traces in data/ (restore the dataset release)")
    item = str(traces[0].relative_to(DATA_DIR))
    wait_observer_idle(GAP + 0.5)
    with record_ws() as ws:
        r = api("POST", "/source", json={"kind": "replay", "items": [item], "speed": 20})
        assert r.status_code == 200 and r.json()["kind"] == "replay"
        arm = api(
            "POST",
            "/record/arm",
            json={"trace_id": "itestx1", "rel_path": "traces/itest/m0/r00/itestx1.parquet",
                  "timeout_s": 5},
        )  # fmt: skip
        assert arm.status_code == 409  # a replay is never recorded as a new trace
        wait_for(
            lambda: any(m["stage"] == "final" for m in predictions(ws.messages(), "replay")),
            30,
            "a final replay prediction",
        )
        assert api("GET", "/health").status_code == 200  # the capture keeps running
        r = api("POST", "/source", json={"kind": "live"})
        assert r.status_code == 200 and r.json()["kind"] == "live"
    msgs = ws.messages()
    replayed = predictions(msgs, "replay")
    assert {m["stage"] for m in replayed} == {"early", "final"}
    assert [m["kind"] for m in msgs if m["type"] == "source"] == ["replay", "live"]
    assert any(m["type"] == "replay_item" and m["trace_id"] == traces[0].stem for m in msgs)
    assert api("GET", "/status").json()["source"] == "live"
