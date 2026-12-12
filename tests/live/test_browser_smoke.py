"""Task 1.11 (live, needs `make up` + internet): Playwright Chromium on the host loads popular
public landing pages through the tunnel.

Flags (BUILD_PLAN 1.11): all traffic goes to the SOCKS5 proxy, local DNS is disabled
(`MAP * ~NOTFOUND`, so any request that tried to bypass the proxy would fail loudly with
ERR_NAME_NOT_RESOLVED), and QUIC is off. One visit per site, sequentially, in a fresh context.
Load times are logged for debugging only; they are not results.
"""

import logging
import time

import httpx
import pytest
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from cipherpeek.tunnel.config import load_tunnel_config

log = logging.getLogger(__name__)
CFG = load_tunnel_config()
CLIENT_API = f"http://127.0.0.1:{CFG.client.control_port}"

SITES = [
    "https://example.com/",
    "https://www.wikipedia.org/",
    "https://www.python.org/",
    "https://www.mozilla.org/en-US/",
    "https://github.com/",
    "https://www.cloudflare.com/",
    "https://www.bbc.com/",
    "https://www.apple.com/",
    "https://www.debian.org/",
    "https://www.rust-lang.org/",
]
LAUNCH_ARGS = [
    f"--proxy-server=socks5://127.0.0.1:{CFG.client.socks_port}",
    "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1",
    "--disable-quic",
]
NAV_TIMEOUT_MS = 45_000
PAUSE_S = 1.0  # modest rate between sites
# Subresource errors that mean the tunnel/proxy path itself failed or was bypassed. Others (a dead
# third-party host, an aborted tracker) are the site's business and are only logged.
TUNNEL_FAILURES = ("ERR_PROXY_CONNECTION_FAILED", "ERR_NAME_NOT_RESOLVED", "ERR_TUNNEL_CONNECTION")


def client_status() -> dict:
    return httpx.get(f"{CLIENT_API}/status", timeout=5).json()


def test_browser_smoke_loads_public_landing_pages() -> None:
    try:
        before = client_status()
    except httpx.HTTPError as exc:
        pytest.fail(f"tunnel client not reachable ({exc}); run `make up` first")
    assert before["tunnel"]["state"] == "connected", before["tunnel"]

    failures: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chromium", headless=True, args=LAUNCH_ARGS)
        try:
            for url in SITES:
                context = browser.new_context()  # clean state per visit
                page = context.new_page()
                sub_errors: list[str] = []
                page.on(
                    "requestfailed",
                    lambda r, errs=sub_errors: errs.append(f"{r.failure} {r.url[:80]}"),
                )
                start = time.monotonic()
                try:
                    response = page.goto(url, wait_until="load", timeout=NAV_TIMEOUT_MS)
                    status = response.status if response else None
                    log.info(
                        "%s loaded in %.2f s, HTTP %s (debug only)",
                        url,
                        time.monotonic() - start,
                        status,
                    )
                except PlaywrightError as exc:
                    failures.append(f"{url}: {exc.message.splitlines()[0]}")
                for err in sub_errors:
                    log.info("  subresource failed: %s", err)
                    if any(code in err for code in TUNNEL_FAILURES):
                        failures.append(f"{url}: tunnel-level subresource failure: {err}")
                context.close()
                time.sleep(PAUSE_S)
        finally:
            browser.close()

    after = client_status()
    assert not failures, "\n".join(failures)
    assert after["tunnel"]["connects"] == before["tunnel"]["connects"], "tunnel reconnected"
    assert after["tunnel"]["state"] == "connected"
    for key in ("up_real", "down_real", "up_frames", "down_frames"):
        assert after["counters"][key] > before["counters"][key], key
