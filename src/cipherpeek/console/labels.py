"""Replay ground truth for the operator (ARCHITECTURE §10, ADR-014): the observer announces each
replayed trace by its opaque id only; the console joins that id with `data/index.jsonl` here.
The observer never reads the index, and this lookup never travels back to it.

Index kinds that name a collection's purpose rather than the site (`overhead`, `parity`: P5/P9
traces the live models never trained on, which the act playlists replay) are reported as the
site's own kind from `configs/sites.yaml`, so the dashboard judges them as monitored sites."""

from collections.abc import Mapping
from pathlib import Path

from cipherpeek.common import index
from cipherpeek.console.stream import Truth

SITE_KINDS = ("monitored", "unmonitored")


class IndexTruth:
    def __init__(self, data: Path, site_kinds: Mapping[str, str] | None = None) -> None:
        self.path = index.index_path(data)
        self.site_kinds = dict(site_kinds or {})
        self._by_id: dict[str, tuple[str, str]] = {}
        self._mtime: float | None = None

    def _load(self) -> None:
        mtime = self.path.stat().st_mtime if self.path.exists() else None
        if mtime == self._mtime:
            return
        self._by_id = {
            r.trace_id: (
                r.site_id,
                self.site_kinds.get(r.site_id, r.kind) if r.kind not in SITE_KINDS else r.kind,
            )
            for r in index.iter_records(self.path)
        }
        self._mtime = mtime

    def __call__(self, trace_id: str) -> Truth | None:
        if trace_id not in self._by_id:
            self._load()  # a collection may have added traces since the last lookup
        hit = self._by_id.get(trace_id)
        return None if hit is None else Truth(hit[0], hit[1], "replay", trace_id)
