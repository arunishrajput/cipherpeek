"""The judge demo launcher (task 5.5) and replay playlists (task 5.3, operator side).

`demo visit <site_id|url>` opens the page in the **shared** launcher, headed, with a fresh profile
(ADR-011/012: same binary, flags, prefs and UA as collection). Like a collection visit it waits for
a quiet tunnel first and closes the browser once the observer has cut the page load, so the close
burst never joins the trace and the live segment looks like a training trace. Unlike a collection
visit it arms no recording: nothing is written to `data/`, and the observer gets no label.

The page load is detected from the observer's own segmenter counters (`/status`): the visit ends
once a kept segment has closed after navigation (at least `dwell_min_s` after the load event, at
most `dwell_max_s` after navigation). Page metadata (status, Navigation Timing load time) is kept
for the operator and for TO, never sent anywhere.

`demo playlist` turns an index selection into a label-free replay playlist: the observer, which
must never read the index, then replays trace files by path (`cipherpeek.observer.replay`).
"""

import contextlib
import random
import time
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from playwright.sync_api import Error as PlaywrightError

from cipherpeek.collector.apis import Apis, InfraError
from cipherpeek.collector.browser import Launcher
from cipherpeek.collector.config import CollectorConfig, SitesConfig
from cipherpeek.collector.visit import Segmenter, nav_error_code
from cipherpeek.common import index
from cipherpeek.observer.replay import write_playlist

Progress = Callable[[str, dict[str, Any]], None]

PAGE_LOAD_JS = """() => {
  const nav = performance.getEntriesByType("navigation")[0];
  return nav && nav.loadEventEnd > 0 ? nav.loadEventEnd - nav.startTime : null;
}"""


def resolve_target(sites: SitesConfig, target: str) -> tuple[str | None, str]:
    """A configured site id -> (id, its landing URL); an https:// URL -> (None, the URL)."""
    if target.startswith("https://"):
        for s in (*sites.sites, *sites.spares):
            if s.url == target:
                return s.id, s.url
        return None, target
    if "://" in target:
        raise ValueError("only https:// URLs can be visited")
    return target, sites.get(target).url  # KeyError for an unknown id


@dataclass
class DemoVisit:
    site_id: str | None  # None for an ad-hoc URL (open world)
    nav_error: str | None
    http_status: int | None
    page_load_ms: float | None
    t_launch: float  # host clock
    t_nav: float
    t_load: float | None
    t_close: float
    segment_closed: bool  # a kept segment ended after navigation before the browser closed
    kept_before: int  # observer segmenter's kept count when the visit started
    chromium_version: str

    @property
    def load_event_s(self) -> float | None:
        return None if self.t_load is None else self.t_load - self.t_nav

    def as_dict(self) -> dict[str, Any]:
        return {**asdict(self), "load_event_s": self.load_event_s}


def observer_segmenter(apis: Apis) -> dict[str, Any]:
    st = apis.observer_status()
    if st.get("source") != "live":
        raise InfraError(f"the observer is in {st.get('source')!r} mode, not live")
    return st["segmenter"]


def demo_visit(
    launcher: Launcher,
    apis: Apis,
    cfg: CollectorConfig,
    seg: Segmenter,
    url: str,
    site_id: str | None,
    progress: Progress | None = None,
) -> DemoVisit:
    """idle → launch (fresh profile) → navigate → load → dwell until the observer cut the load
    → close. Raises InfraError when the stack, not the site, is the problem. `progress` (the
    console) hears each stage: waiting, launching, navigating, loaded {…}, closing."""
    v = cfg.visit
    say = progress or (lambda stage, info: None)
    say("waiting", {})
    apis.wait_idle(
        seg.idle_gap_s + v.idle_margin_s, v.idle_confirm_s, v.idle_wait_max_s, v.poll_interval_s
    )
    kept_before = int(observer_segmenter(apis)["kept"])
    nav_error = http_status = page_load_ms = t_load = None
    closed = False
    say("launching", {})
    t_launch = time.time()
    with launcher.launch() as ctx:
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        chromium = ctx.browser.version if ctx.browser else "unknown"
        say("navigating", {})  # the console binds the site's truth from here, not from the launch
        t_nav = time.time()
        try:
            resp = page.goto(url, wait_until="load", timeout=v.nav_timeout_s * 1000)
            t_load = time.time()
            http_status = resp.status if resp else None
        except PlaywrightError as exc:
            nav_error = nav_error_code(exc)
        if nav_error is None:
            with contextlib.suppress(PlaywrightError):  # navigated away mid-check
                page_load_ms = page.evaluate(PAGE_LOAD_JS)
        say(
            "loaded",
            {"nav_error": nav_error, "http_status": http_status, "page_load_ms": page_load_ms},
        )
        closed = dwell_until_cut(
            apis, kept_before, t_nav, t_load, v.dwell_min_s, v.dwell_max_s, v.poll_interval_s
        )
        t_close = time.time()
        say("closing", {"segment_closed": closed})
    return DemoVisit(
        site_id=site_id,
        nav_error=nav_error,
        http_status=http_status,
        page_load_ms=page_load_ms,
        t_launch=t_launch,
        t_nav=t_nav,
        t_load=t_load,
        t_close=t_close,
        segment_closed=closed,
        kept_before=kept_before,
        chromium_version=chromium,
    )


def dwell_until_cut(
    apis: Apis,
    kept_before: int,
    t_nav: float,
    t_load: float | None,
    dwell_min_s: float,
    dwell_max_s: float,
    poll_s: float,
) -> bool:
    """Keep the page open until the observer has closed a kept segment (the page load) since the
    visit started, within the dwell bounds. True if it did."""
    earliest = (t_load or t_nav) + dwell_min_s
    latest = t_nav + dwell_max_s
    while True:
        cut = int(observer_segmenter(apis)["kept"]) > kept_before
        now = time.time()
        if (cut and now >= earliest) or now >= latest:
            return cut
        time.sleep(poll_s)


# --- replay playlists (operator side) ------------------------------------------------------------


@dataclass(frozen=True)
class PlaylistPick:
    rel_path: str
    site_id: str  # for the operator's terminal only; never written to the playlist


def pick_traces(
    records: Sequence[index.IndexRecord],
    env: str,
    mode_tag: str,
    kinds: Sequence[str],
    sites: Sequence[str] | None,
    rounds: Sequence[str] | None,
    per_site: int,
    seed: int,
) -> list[PlaylistPick]:
    """OK traces of (env, mode tag): `per_site` per site, chosen and ordered with `seed`
    (sites in the order given, else shuffled)."""
    ok = [
        r
        for r in index.select(records, mode_tag=mode_tag, env=env, status="ok")
        if r.kind in kinds
        and (sites is None or r.site_id in sites)
        and (rounds is None or r.round_id in rounds)
    ]
    by_site: dict[str, list[index.IndexRecord]] = defaultdict(list)
    for r in sorted(ok, key=lambda r: r.trace_id):
        by_site[r.site_id].append(r)
    if sites is not None:
        missing = [s for s in sites if s not in by_site]
        if missing:
            raise ValueError(f"no OK traces for {missing} in {env}/{mode_tag}")
    rng = random.Random(seed)
    order = list(sites) if sites is not None else sorted(by_site)
    if sites is None:
        rng.shuffle(order)
    picks = []
    for site in order:
        chosen = rng.sample(by_site[site], min(per_site, len(by_site[site])))
        for r in chosen:
            tp = index.trace_file(Path(), r)
            picks.append(PlaylistPick(tp.as_posix(), r.site_id))
    if not picks:
        raise ValueError(f"no OK traces match in {env}/{mode_tag}")
    return picks


def make_playlist(path: Path, picks: Sequence[PlaylistPick]) -> None:
    write_playlist(path, [p.rel_path for p in picks])
