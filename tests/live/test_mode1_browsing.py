"""Task 7.5 (live, needs `make up` + internet): Chromium loads every monitored site with the
tunnel in Mode 1, through the shared collection launcher (headless, fresh profile, ADR-011/012),
and the defense is visible in the counters: padding and PAD frames in both directions.

One visit per site, sequentially, with a modest pause. Load times are logged for debugging only;
they are not results. The tunnel is switched back to Mode 0 afterwards.
"""

import logging
import time

import httpx
import pytest
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from cipherpeek.collector.browser import Launcher
from cipherpeek.collector.config import load_collector_config, load_sites
from cipherpeek.tunnel.config import load_tunnel_config

log = logging.getLogger(__name__)
TUNNEL = load_tunnel_config()
CLIENT_API = f"http://127.0.0.1:{TUNNEL.client.control_port}"
PAUSE_S = 1.0


def put_mode(mode: int) -> dict:
    r = httpx.put(f"{CLIENT_API}/mode", json={"mode": mode}, timeout=10)
    assert r.status_code == 200, r.text
    return r.json()


def test_every_monitored_site_loads_in_mode1() -> None:
    try:
        st = put_mode(1)
    except httpx.HTTPError as exc:
        pytest.fail(f"tunnel client not reachable ({exc}); run `make up` first")
    assert st["mode_exit"] == 1 and st["synced"]
    cfg, sites = load_collector_config(), load_sites()
    before = st["counters"]
    failures: list[str] = []
    try:
        with sync_playwright() as pw:
            launcher = Launcher(cfg, pw, headless=True)
            launcher.preflight()
            for site in sites.by_kind("monitored"):
                with launcher.launch() as ctx:
                    page = ctx.pages[0] if ctx.pages else ctx.new_page()
                    start = time.monotonic()
                    try:
                        resp = page.goto(
                            site.url, wait_until="load", timeout=cfg.visit.nav_timeout_s * 1000
                        )
                        status = resp.status if resp else None
                        log.info(
                            "%s loaded in %.2f s, HTTP %s (debug only)",
                            site.id,
                            time.monotonic() - start,
                            status,
                        )
                        if status is None or status >= 400:
                            failures.append(f"{site.id}: HTTP {status}")
                        elif not site.final_host_ok(page.url):
                            failures.append(f"{site.id}: ended on another host")
                    except PlaywrightError as exc:
                        failures.append(f"{site.id}: {exc.message.splitlines()[0]}")
                time.sleep(PAUSE_S)
        after = httpx.get(f"{CLIENT_API}/status", timeout=5).json()
    finally:
        put_mode(0)
    assert not failures, "\n".join(failures)
    assert after["tunnel"]["connects"] == st["tunnel"]["connects"], "tunnel reconnected"
    assert after["mode_tag"] == st["mode_tag"] and after["synced"]
    for d in ("up", "down"):
        for key in ("real", "pad", "dummy"):
            assert after["counters"][f"{d}_{key}"] > before[f"{d}_{key}"], f"{d}_{key}"
