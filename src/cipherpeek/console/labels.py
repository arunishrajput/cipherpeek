"""Replay ground truth for the operator (ARCHITECTURE §10, ADR-014): the observer announces each
replayed trace by its opaque id only; the console joins that id with `data/index.jsonl` here.
The observer never reads the index, and this lookup never travels back to it."""

from pathlib import Path

from cipherpeek.common import index
from cipherpeek.console.stream import Truth


class IndexTruth:
    def __init__(self, data: Path) -> None:
        self.path = index.index_path(data)
        self._by_id: dict[str, tuple[str, str]] = {}
        self._mtime: float | None = None

    def _load(self) -> None:
        mtime = self.path.stat().st_mtime if self.path.exists() else None
        if mtime == self._mtime:
            return
        self._by_id = {r.trace_id: (r.site_id, r.kind) for r in index.iter_records(self.path)}
        self._mtime = mtime

    def __call__(self, trace_id: str) -> Truth | None:
        if trace_id not in self._by_id:
            self._load()  # a collection may have added traces since the last lookup
        hit = self._by_id.get(trace_id)
        return None if hit is None else Truth(hit[0], hit[1], "replay", trace_id)
