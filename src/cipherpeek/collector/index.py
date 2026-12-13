"""The dataset index `data/index.jsonl` (DATASET.md §7): one JSON object per slot attempt,
append-only, written only by the collector. The observer never reads it (THREAT_MODEL §5.6).

Labels (`site_id`) and page metadata live here, never in trace files. Page metadata is for
quality checks and TO only, never a feature.
"""

import json
import logging
import os
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

log = logging.getLogger(__name__)
INDEX_NAME = "index.jsonl"
Status = Literal["ok", "quarantined"]


class IndexRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    trace_id: str
    site_id: str
    kind: Literal["monitored", "unmonitored", "parity", "overhead", "calib"]
    mode_tag: str
    mode: int
    defense_config_id: str | None
    round_id: str
    slot: int  # visit number of this site within the round (1-based)
    attempt: int  # 1-based, across runs
    env: str
    collected_at: str  # ISO 8601 UTC, at navigation
    status: Status
    reject_reason: str | None
    flags: list[str]
    n_packets: int
    bytes_out: int
    bytes_in: int
    duration_s: float | None
    cap_hit: bool
    end_reason: str | None
    page_load_ms: float | None
    load_event_s: float | None  # load event - navigation (host clock)
    start_offset_s: float | None  # trace start - navigation (negative: before navigation)
    skipped_short: int | None = None  # short fragments discarded before the trace (P3 schema 2)
    http_status: int | None
    final_host_ok: bool | None
    nav_error: str | None  # a code (net::ERR_*, timeout), never a message or URL
    captcha: bool | None
    consent: bool | None
    chromium_version: str
    collector_version: str
    segmenter_version: str | None
    tunnel_counters: dict[str, int]  # up/down real/wire bytes over the visit window
    shaping_delay_ms: float | None  # Mode 1/2 (P7+); None in Mode 0
    visit_s: float  # wall time of the attempt


def index_path(data: Path) -> Path:
    return data / INDEX_NAME


def append(path: Path, record: IndexRecord) -> None:
    """One line per call, flushed and fsynced: a crash loses at most the line being written."""
    path.parent.mkdir(parents=True, exist_ok=True)
    line = record.model_dump_json() + "\n"
    with path.open("a", encoding="utf-8") as fh:
        fh.write(line)
        fh.flush()
        os.fsync(fh.fileno())


def read(path: Path) -> list[IndexRecord]:
    return list(iter_records(path))


def iter_records(path: Path) -> Iterator[IndexRecord]:
    if not path.exists():
        return
    with path.open(encoding="utf-8") as fh:
        for n, line in enumerate(fh, 1):
            if not line.strip():
                continue
            try:
                yield IndexRecord.model_validate_json(line)
            except ValueError:
                # Only a torn last line (crash mid-write) is expected here; report, don't stop.
                log.warning("%s:%d: unreadable index line skipped", path.name, n)


def select(
    records: Iterable[IndexRecord],
    mode_tag: str | None = None,
    env: str | None = None,
    status: str | None = None,
) -> list[IndexRecord]:
    return [
        r
        for r in records
        if (mode_tag is None or r.mode_tag == mode_tag)
        and (env is None or r.env == env)
        and (status is None or r.status == status)
    ]


def write_lines(path: Path, records: Iterable[IndexRecord]) -> int:
    """Write records as a fresh JSONL file (used by pack); returns the count."""
    n = 0
    with path.open("w", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r.model_dump(mode="json")) + "\n")
            n += 1
    return n
