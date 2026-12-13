"""Task 6.5: screenshots of every dashboard state → docs/screenshots/p6-<state>-<W>x<H>.png.

Needs the stack (`make up`), internet (two real visits) and a built UI (`make web`). The script
starts its own fresh console on --port (so the idle state really is idle) and, for the
"component disconnected" state, a second console whose observer and exit endpoints point at
dead ports. Visits are started by clicking the dashboard's own buttons, so the judge path is the
one exercised. Every page's browser console is watched; any error or warning fails the run.

  uv run python scripts/dashboard_screens.py [--background-site w3c] [--playlist p5-host-replay]

Headed Chromium windows (the judge browser) open on the Mac's screen during the two visits.
"""

import argparse
import contextlib
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path

import yaml
from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "screenshots"
SIZES = {"big": (1920, 1080), "small": (1366, 768)}
DEAD = "http://127.0.0.1:9"  # discard port: nothing listens


@contextlib.contextmanager
def console(port: int, config: Path | None = None) -> Iterator[str]:
    cmd = ["uv", "run", "cipherpeek", "console", "serve", "--port", str(port)]
    if config:
        cmd += ["--config", str(config)]
    proc = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}/"
    try:
        import urllib.request

        for _ in range(60):
            with contextlib.suppress(OSError):
                urllib.request.urlopen(url + "api/state", timeout=1)
                break
            time.sleep(0.5)
        else:
            raise RuntimeError(f"console on :{port} did not start")
        yield url
    finally:
        proc.terminate()
        proc.wait(10)


class Shots:
    def __init__(self, browser, url: str) -> None:
        self.errors: list[str] = []
        self.pages: dict[str, Page] = {}
        for name, (w, h) in SIZES.items():
            p = browser.new_page(viewport={"width": w, "height": h})
            p.on("console", lambda m, n=name: self._console(n, m))
            p.on("pageerror", lambda e, n=name: self.errors.append(f"{n}: pageerror {e}"))
            p.goto(url)
            self.pages[name] = p
        time.sleep(2.5)  # snapshot + a few status messages

    def _console(self, name: str, m) -> None:  # noqa: ANN001
        if m.type in ("error", "warning"):
            self.errors.append(f"{name}: {m.type} {m.text}")

    @property
    def big(self) -> Page:
        return self.pages["big"]

    def shoot(self, state: str, sizes: tuple[str, ...] = ("big", "small")) -> None:
        for name in sizes:
            w, h = SIZES[name]
            path = OUT / f"p6-{state}-{w}x{h}.png"
            self.pages[name].screenshot(path=path)
            print(f"  {path.relative_to(ROOT)}")

    def close(self) -> None:
        for p in self.pages.values():
            p.close()


def wait_for(page: Page, check, timeout_s: float, what: str) -> None:  # noqa: ANN001
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        if check(page):
            return
        time.sleep(0.15)
    raise TimeoutError(f"timed out waiting for {what}")


def visit_done(p: Page) -> bool:
    line = p.locator(".visit-line").inner_text().lower()
    return "done" in line or "failed" in line


def visit_of(p: Page, site: str) -> bool:
    return p.locator(".visit-line").inner_text().strip().startswith(site)


def final_for(p: Page, site: str) -> bool:
    """The verdict panel shows a FINAL guess whose ground truth is this visit's site."""
    if not p.locator(".stage-final").count() or not p.locator(".truth").count():
        return False
    return f"opened {site}" in p.locator(".truth").inner_text()


def replayed_final(p: Page) -> bool:
    if not p.locator(".stage-final").count() or not p.locator(".truth").count():
        return False
    return "replayed" in p.locator(".truth").inner_text().lower()


def wait_quiet(p: Page, timeout_s: float = 60) -> None:
    wait_for(p, lambda q: q.locator(".wave-quiet").is_visible(), timeout_s, "a quiet waveform")


def judge_visit(s: Shots, site: str, mid_state: str | None, final_state: str) -> str:
    p = s.big
    if p.get_by_role("button", name=site, exact=True).count():
        p.get_by_role("button", name=site, exact=True).click()
    else:
        p.get_by_label("Not in the training set:").select_option(site)
        p.get_by_role("button", name="Open", exact=True).click()
    wait_for(p, lambda q: visit_of(q, site) and not visit_done(q), 30, f"the {site} visit to start")
    if mid_state:
        wait_for(p, lambda q: q.locator(".reading, .stage-early").count() > 0, 90, "a page load")
        time.sleep(0.6)
        s.shoot(mid_state, ("big",))
    wait_for(p, visit_done, 120, "the visit to finish")
    wait_for(p, lambda q: final_for(q, site), 20, f"the final guess on the {site} load")
    time.sleep(1.0)
    s.shoot(final_state)
    return p.locator(".verdict").inner_text().splitlines()[1:4]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--site", default="python", help="monitored site for the live states")
    ap.add_argument("--background-site", default="w3c", help="unmonitored site (UNKNOWN state)")
    ap.add_argument("--playlist", default="p5-host-replay")
    ap.add_argument("--port", type=int, default=8090)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        with console(args.port) as url:
            s = Shots(browser, url)
            print("idle")
            wait_quiet(s.big)
            s.shoot("idle")
            print(f"live load + final ({args.site})")
            print("  verdict:", judge_visit(s, args.site, "live-load", "final"))
            print(f"unknown ({args.background_site}, not in the training set)")
            wait_quiet(s.big)
            verdict = judge_visit(s, args.background_site, None, "unknown")
            print("  verdict:", verdict)
            if not s.big.locator(".name-unknown").count():
                print("  NOTE: the observer did not answer UNKNOWN for this site")
            print(f"replay ({args.playlist})")
            p = s.big
            p.get_by_label("Replay playlist").select_option(args.playlist)
            p.get_by_label("Replay speed").select_option("2")
            p.get_by_role("button", name="Replay", exact=True).click()
            wait_for(p, lambda q: q.locator(".replay-banner").count() > 0, 15, "the REPLAY banner")
            wait_for(p, replayed_final, 90, "a replayed final")
            time.sleep(1.0)
            s.shoot("replay")
            p.get_by_role("button", name="Back to live").click()
            wait_for(p, lambda q: q.locator(".replay-banner").count() == 0, 15, "live again")
            print("results view")
            p.get_by_role("button", name="Results").click()
            wait_for(p, lambda q: q.locator(".card").count() > 0, 15, "result cards")
            time.sleep(1.5)
            s.shoot("results", ("big",))
            errors += s.errors
            s.close()
        print("component disconnected (observer + exit unreachable)")
        cfg = yaml.safe_load((ROOT / "configs" / "console.yaml").read_text())
        cfg["endpoints"].update(
            observer_api=DEAD, observer_ws=DEAD.replace("http", "ws") + "/ws/events", exit_api=DEAD
        )
        with tempfile.TemporaryDirectory() as tmp:
            dead_cfg = Path(tmp) / "console-dead.yaml"
            dead_cfg.write_text(yaml.safe_dump(cfg))
            with console(args.port + 1, dead_cfg) as url:
                s = Shots(browser, url)
                s.shoot("disconnected")
                errors += s.errors
                s.close()
        browser.close()
    if errors:
        print("browser console errors/warnings:", *errors, sep="\n  ")
        return 1
    print("no browser console errors or warnings")
    return 0


if __name__ == "__main__":
    sys.exit(main())
