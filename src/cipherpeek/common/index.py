"""Reading the dataset index `data/index.jsonl` (DATASET.md §7) and hashing a selection of traces.

The index is append-only and written only by the collector (`cipherpeek.collector.index` owns the
write side). It holds the labels (`site_id`) and operator metadata; trace files never do. This
read side lives in `common` so that training (`cipherpeek.models`) can select labelled traces
without importing the collector.

The observer path never reads the index (THREAT_MODEL §5.6): `capture`, `features` and `observer`
must not import this module (`tests/threat_model/test_import_boundaries.py`).

Page metadata in the index is for quality checks and time overhead only, never a feature.
"""

import hashlib
import logging
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from cipherpeek.common.tracestore import trace_path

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
    shaping_held_frames: int | None = None  # frames held back by both shapers (P9; mean hold =
    #   shaping_delay_ms / shaping_held_frames); None on older lines
    mode2: dict[str, Any] | None = None  # Mode 2 (P9): point + each end's view of the load
    #   (template, routing, cells by kind, max hold); operator-side, like every index field
    visit_s: float  # wall time of the attempt
    headless: bool | None = None  # browser mode of the visit (P5); None on older lines, which
    #   were all collected headless (configs/collector.yaml browser.headless)


def index_path(data: Path) -> Path:
    return data / INDEX_NAME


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


def trace_file(data: Path, r: IndexRecord, area: str = "traces") -> Path:
    return data / trace_path(r.env, r.mode_tag, r.round_id, r.trace_id, area=area).rel_path


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def data_hash(data: Path, ok: Iterable[IndexRecord]) -> str:
    """sha256 over sorted "<trace_id> <file sha256>" lines of the selected OK traces.

    This is the `data_hash` in every provenance block (EXPERIMENTS §6): the dataset report and
    the training/eval harness compute it the same way, so equal selections give equal hashes.
    """
    lines = sorted(f"{r.trace_id} {file_sha256(trace_file(data, r))}" for r in ok)
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()
