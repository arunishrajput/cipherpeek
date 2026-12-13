"""Judge visits from the dashboard (FR-UI7, task 6.1): the site picker's button opens the page in
the **shared** launcher, headed, with a fresh profile (ARCHITECTURE §11, ADR-011/012), exactly
like `cipherpeek demo visit`.

Playwright's sync API must stay on one thread, so a single worker thread owns the browser
session (opened on the first visit and kept, so later visits skip the preflight) and runs one
visit at a time. Progress events go back to the event loop through `post` (the console wraps
`loop.call_soon_threadsafe`). If the stack or the browser fails, the session is closed and the
next visit opens a fresh one.

The tunnel counters are read at launch and after close, for the BO gauge (EXPERIMENTS §3.4).
Nothing here tells the observer which site is being loaded.
"""

import contextlib
import logging
import queue
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any, Protocol

log = logging.getLogger(__name__)

STOP = None
JOIN_TIMEOUT_S = 5


class VisitBusy(Exception):
    pass


@dataclass(frozen=True)
class VisitRequest:
    visit_id: str
    site_id: str
    kind: str
    url: str  # stays in this module and the browser; never posted to the UI


class SessionLike(Protocol):
    def client_counters(self) -> dict[str, int]: ...

    def visit(
        self, url: str, site_id: str, progress: Callable[[str, dict[str, Any]], None]
    ) -> dict[str, Any]: ...


SessionFactory = Callable[[], contextlib.AbstractContextManager[SessionLike]]
Post = Callable[[dict[str, Any]], None]


class VisitWorker:
    def __init__(self, session_factory: SessionFactory, post: Post) -> None:
        self.session_factory = session_factory
        self.post = post
        self._queue: queue.Queue[VisitRequest | None] = queue.Queue()
        self._busy = threading.Lock()
        self._thread = threading.Thread(target=self._run, name="judge-visits", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._queue.put(STOP)
        self._thread.join(JOIN_TIMEOUT_S)

    @property
    def busy(self) -> bool:
        return self._busy.locked()

    def submit(self, site_id: str, kind: str, url: str) -> VisitRequest:
        if not self._busy.acquire(blocking=False):
            raise VisitBusy("a visit is already running")
        req = VisitRequest(uuid.uuid4().hex[:8], site_id, kind, url)
        self._emit(req, "queued")
        self._queue.put(req)
        return req

    def _emit(self, req: VisitRequest, stage: str, **info: Any) -> None:
        self.post(
            {
                "visit_id": req.visit_id,
                "site_id": req.site_id,
                "kind": req.kind,
                "stage": stage,
                "t": time.time(),
                **info,
            }
        )

    def _run(self) -> None:
        with contextlib.ExitStack() as stack:
            session: SessionLike | None = None
            while (req := self._queue.get()) is not STOP:
                try:
                    if session is None:
                        self._emit(req, "starting")
                        session = stack.enter_context(self.session_factory())
                    final = ("done", self._visit(session, req))
                except Exception as exc:  # noqa: BLE001 - any failure ends this visit, not the worker
                    log.warning("judge visit %s failed: %s", req.visit_id, exc)
                    final = ("error", {"error": (str(exc) or type(exc).__name__)[:300]})
                    session = None
                    with contextlib.suppress(Exception):
                        stack.close()  # a broken session is rebuilt for the next visit
                self._busy.release()  # before the final event: "done" means a new visit may start
                self._emit(req, final[0], **final[1])

    def _visit(self, session: SessionLike, req: VisitRequest) -> dict[str, Any]:
        def progress(stage: str, info: dict[str, Any]) -> None:
            if stage == "launching":
                self._emit(req, stage, counters_before=session.client_counters(), **info)
            else:
                self._emit(req, stage, **info)

        result = session.visit(req.url, req.site_id, progress)
        return {"counters_after": session.client_counters(), **result}


# --- the real session (Playwright, the shared launcher) ---------------------------------------


class DemoSession:
    """`collector.run.open_session(…, headless=False)` + `collector.demo.demo_visit`."""

    def __init__(self, s: Any) -> None:
        self.s = s

    def client_counters(self) -> dict[str, Any]:
        """The client's counters + both ends' shaping delay so far (console.stream)."""
        from cipherpeek.collector.apis import InfraError
        from cipherpeek.console.stream import with_shaping_delay

        counters = self.s.apis.client_status()["counters"]
        try:
            exit_counters = self.s.apis.exit_stats()["counters"]
        except InfraError:
            exit_counters = None  # the gauge shows "—" for the delay, the visit goes on
        return with_shaping_delay(counters, exit_counters)

    def visit(
        self, url: str, site_id: str, progress: Callable[[str, dict[str, Any]], None]
    ) -> dict[str, Any]:
        from cipherpeek.collector.demo import demo_visit

        v = demo_visit(self.s.launcher, self.s.apis, self.s.cfg, self.s.seg, url, site_id, progress)
        return {
            "nav_error": v.nav_error,
            "http_status": v.http_status,
            "page_load_ms": v.page_load_ms,
            "load_event_s": v.load_event_s,
            "segment_closed": v.segment_closed,
            "open_s": v.t_close - v.t_nav,
            "chromium_version": v.chromium_version,
        }


@contextlib.contextmanager
def demo_session() -> Iterator[DemoSession]:
    from cipherpeek.collector.config import load_collector_config, load_sites
    from cipherpeek.collector.run import open_session
    from cipherpeek.common.paths import data_dir

    cfg, sites = load_collector_config(), load_sites()
    with open_session(cfg, sites, data_dir(), headless=False) as s:
        yield DemoSession(s)
