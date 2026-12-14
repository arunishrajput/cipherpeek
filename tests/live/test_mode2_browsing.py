"""Task 9.3 (live, needs `make up` + internet + the Mode 2 books): Chromium loads every monitored
site with the tunnel in Mode 2 (the primary operating point), through the shared collection
launcher (headless, fresh profile, ADR-011/012).

Before each visit the tunnel is left quiet for longer than `new_load_ms`, so each visit is its own
page load. Each load must be routed by its destination to a template of the site's own anonymity
set, and the exit must play the same template. Load times are logged for debugging only; they
are not results. The tunnel is switched back to Mode 0 afterwards.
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
from cipherpeek.tunnel.policies.mode2 import load_policies

log = logging.getLogger(__name__)
TUNNEL = load_tunnel_config()
CLIENT_API = f"http://127.0.0.1:{TUNNEL.client.control_port}"
EXIT_API = f"http://127.0.0.1:{TUNNEL.exit.stats_port}"
OBSERVER_IDLE = "http://127.0.0.1:7002/idle"
QUIET_S = TUNNEL.shaping.mode2.new_load_ms / 1000 + 0.5
QUIET_WAIT_MAX_S = 90  # the longest template plays ~26 s after its load


def put_mode(mode: int) -> dict:
    r = httpx.put(f"{CLIENT_API}/mode", json={"mode": mode}, timeout=10)
    assert r.status_code == 200, r.text
    return r.json()


def wait_quiet() -> None:
    deadline = time.monotonic() + QUIET_WAIT_MAX_S
    while time.monotonic() < deadline:
        if httpx.get(OBSERVER_IDLE, timeout=5).json()["idle_s"] >= QUIET_S:
            return
        time.sleep(0.25)
    pytest.fail(f"the tunnel was not quiet for {QUIET_S} s within {QUIET_WAIT_MAX_S} s")


def test_every_monitored_site_loads_in_mode2_routed_to_its_own_set() -> None:
    policies = load_policies(TUNNEL, on_missing=lambda msg: None)
    if not policies:
        pytest.skip("no Mode 2 books in artifacts/mode2 (run `cipherpeek mode2 build`)")
    primary = policies[0]
    try:
        st = put_mode(2)
    except httpx.HTTPError as exc:
        pytest.fail(f"tunnel client not reachable ({exc}); run `make up` first")
    assert st["mode_exit"] == 2 and st["synced"] and st["mode_tag"] == primary.mode_tag
    cfg, sites = load_collector_config(), load_sites()
    failures: list[str] = []
    try:
        with sync_playwright() as pw:
            launcher = Launcher(cfg, pw, headless=True)
            launcher.preflight()
            for site in sites.by_kind("monitored"):
                wait_quiet()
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
                cur = httpx.get(f"{CLIENT_API}/status", timeout=5).json()["mode2"]["current"]
                exit_cur = httpx.get(f"{EXIT_API}/stats", timeout=5).json()["mode2"][0]["current"]
                want = primary.site_set[site.id]
                if cur["routed"] != "destination" or (
                    primary.book.template_set.get(cur["template"]) != want
                ):
                    failures.append(f"{site.id}: routed {cur['routed']} to {cur['template']}")
                if (exit_cur["load"], exit_cur["template"]) != (cur["load"], cur["template"]):
                    failures.append(f"{site.id}: the exit plays {exit_cur}, the client {cur}")
        after = httpx.get(f"{CLIENT_API}/status", timeout=5).json()
    finally:
        put_mode(0)
    assert not failures, "\n".join(failures)
    assert after["tunnel"]["connects"] == st["tunnel"]["connects"], "tunnel reconnected"
    assert after["mode_tag"] == st["mode_tag"] and after["synced"]
