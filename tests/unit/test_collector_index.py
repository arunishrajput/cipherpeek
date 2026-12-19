"""The append-only dataset index (DATASET.md §7)."""

from pathlib import Path

import pytest
from collector_fakes import record
from pydantic import ValidationError

from cipherpeek.collector import index
from cipherpeek.collector.plan import Slot

SLOT = Slot("r01", "python", "monitored", 1)


def test_append_and_read_round_trip(tmp_path: Path) -> None:
    p = index.index_path(tmp_path)
    a, b = record(SLOT), record(SLOT, attempt=2, status="quarantined")
    index.append(p, a)
    index.append(p, b)
    assert index.read(p) == [a, b]
    assert index.read(tmp_path / "missing.jsonl") == []


def test_a_torn_last_line_is_skipped(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    p = index.index_path(tmp_path)
    good = record(SLOT)
    index.append(p, good)
    with p.open("a") as fh:
        fh.write(good.model_dump_json()[:40])  # crash mid-write
    assert index.read(p) == [good]
    assert "unreadable index line" in caplog.text


def test_select() -> None:
    recs = [
        record(SLOT),
        record(SLOT, status="quarantined"),
        record(SLOT, mode_tag="m1-abcd1234", mode=1),
        record(SLOT, env="office"),
    ]
    assert len(index.select(recs, mode_tag="m0")) == 3
    assert len(index.select(recs, mode_tag="m0", env="home-wifi", status="ok")) == 1


def test_records_are_strict() -> None:
    with pytest.raises(ValidationError):
        record(SLOT, url="https://www.python.org/")  # no URLs or other extra fields
    with pytest.raises(ValidationError):
        record(SLOT, status="maybe")
