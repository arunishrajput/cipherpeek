"""Phase 0 browser smoke test: load https://example.com directly (no proxy) in Playwright Chromium.

Uses the full Chromium binary (channel="chromium") in new headless mode, the same binary and mode
the collector will use (ADR-011). Prints the page title and the Chromium version.
"""

import sys

from playwright.sync_api import sync_playwright

URL = "https://example.com"
EXPECTED_TITLE = "Example Domain"


def main() -> int:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chromium", headless=True)
        try:
            page = browser.new_page()
            page.goto(URL, wait_until="load")
            title = page.title()
            print(f"title: {title}")
            print(f"chromium: {browser.version}")
        finally:
            browser.close()
    return 0 if title == EXPECTED_TITLE else 1


if __name__ == "__main__":
    sys.exit(main())
