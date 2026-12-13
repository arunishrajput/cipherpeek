"""The dataset index `data/index.jsonl` (DATASET.md §7): one JSON object per slot attempt,
append-only, written only by the collector. The observer never reads it (THREAT_MODEL §5.6).

This module owns the write side. The record schema and the read side live in
`cipherpeek.common.index` (so training can read labels without importing the collector) and are
re-exported here.

Labels (`site_id`) and page metadata live here, never in trace files. Page metadata is for
quality checks and TO only, never a feature.
"""

import json
import os
from collections.abc import Iterable
from pathlib import Path

from cipherpeek.common.index import (
    INDEX_NAME,
    IndexRecord,
    Status,
    index_path,
    iter_records,
    read,
    select,
)

__all__ = [
    "INDEX_NAME",
    "IndexRecord",
    "Status",
    "append",
    "index_path",
    "iter_records",
    "read",
    "select",
    "write_lines",
]


def append(path: Path, record: IndexRecord) -> None:
    """One line per call, flushed and fsynced: a crash loses at most the line being written."""
    path.parent.mkdir(parents=True, exist_ok=True)
    line = record.model_dump_json() + "\n"
    with path.open("a", encoding="utf-8") as fh:
        fh.write(line)
        fh.flush()
        os.fsync(fh.fileno())


def write_lines(path: Path, records: Iterable[IndexRecord]) -> int:
    """Write records as a fresh JSONL file (used by pack); returns the count."""
    n = 0
    with path.open("w", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r.model_dump(mode="json")) + "\n")
            n += 1
    return n
