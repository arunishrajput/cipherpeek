"""Phase 2 observer integration checks (tasks 2.9 + acceptance): packet sizes on the observed link
never exceed one MSS (offloads really are off), and one Chromium page load through the tunnel with
recording armed produces exactly one 3-column trace file."""

import shutil
import uuid
from types import ModuleType

import pyarrow.parquet as pq
from playwright.sync_api import sync_playwright
from stackutil import (
    CFG,
    DATA_DIR,
    OBS,
    ORIGIN,
    arm,
    observer_status,
    record_ws,
    socks_client,
    wait_observer_idle,
    wait_record,
)

from cipherpeek.common.schema import TRACE_COLUMNS
from cipherpeek.common.tracestore import read_trace

LAUNCH_ARGS = [  # as in tests/live/test_browser_smoke.py: proxy only, remote DNS, no QUIC
    f"--proxy-server=socks5://127.0.0.1:{CFG.client.socks_port}",
    "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1",
    "--disable-quic",
]


def test_max_length_is_one_mss_during_bulk_download(origin: ModuleType) -> None:
    drops_before = observer_status()["capture"]["queue_drops"]
    with record_ws() as ws, socks_client() as http:
        body = http.get(f"{ORIGIN}/files/10m.bin").raise_for_status().content
        assert len(body) == origin.FILES["10m.bin"]
    lengths = [n for _, _, n in ws.packets()]
    assert len(lengths) > len(body) // CFG.network.mss  # the whole download was seen
    assert max(lengths) <= CFG.network.mss, max(lengths)  # no offload super-frames
    assert max(lengths) == CFG.network.mss  # bulk data fills whole segments
    assert observer_status()["capture"]["queue_drops"] == drops_before


def test_one_chromium_page_load_produces_exactly_one_trace_file() -> None:
    trace_id = f"itest{uuid.uuid4().hex[:12]}"
    folder = DATA_DIR / "traces" / "itest-chromium" / "m0" / "r00"
    rel = f"traces/itest-chromium/m0/r00/{trace_id}.parquet"
    wait_observer_idle(OBS.segmenter.idle_gap_s + 0.5)
    try:
        arm(trace_id, rel)
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chromium", headless=True, args=LAUNCH_ARGS)
            try:
                context = browser.new_context(ignore_https_errors=True)  # origin is self-signed
                response = context.new_page().goto(f"{ORIGIN}/page.html", wait_until="load")
                assert response is not None and response.status == 200
            finally:
                browser.close()
        rec = wait_record(trace_id)
        assert rec["state"] == "done", rec
        files = list(folder.iterdir())
        assert [f.name for f in files] == [f"{trace_id}.parquet"]
        assert tuple(pq.read_schema(files[0]).names) == TRACE_COLUMNS
        trace = read_trace(files[0])
        assert len(trace) == rec["n_packets"] >= OBS.segmenter.min_packets
        assert int(trace["length"][trace["direction"] == 1].sum()) == rec["bytes_out"]
        assert int(trace["length"][trace["direction"] == -1].sum()) == rec["bytes_in"]
    finally:
        shutil.rmtree(DATA_DIR / "traces" / "itest-chromium", ignore_errors=True)
