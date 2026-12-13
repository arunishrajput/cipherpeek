"""Dataset report and pack/unpack on a synthetic data dir (no stack needed)."""

import subprocess
import tarfile
from pathlib import Path

import numpy as np
import pyarrow as pa
import pytest
from collector_fakes import record

from cipherpeek.collector import index
from cipherpeek.collector.config import Site, SitesConfig
from cipherpeek.collector.pack import pack, unpack
from cipherpeek.collector.plan import Slot
from cipherpeek.collector.report import build_report, figures, trace_file
from cipherpeek.common.schema import TRACE_DTYPE
from cipherpeek.common.tracestore import write_trace

SITES = SitesConfig(
    sites=(
        Site(id="aa", url="https://aa.org/", kind="monitored", group_hint="g", notes=""),
        Site(id="bb", url="https://bb.org/", kind="monitored", group_hint="g", notes=""),
        Site(id="uu", url="https://uu.org/", kind="unmonitored", group_hint="w", notes=""),
    ),
    spares=(),
)


def trace(n: int) -> np.ndarray:
    t = np.zeros(n, dtype=TRACE_DTYPE)
    t["t"] = np.linspace(0, 1, n)
    t["direction"] = np.where(np.arange(n) % 3 == 0, 1, -1)
    t["length"] = 1448
    return t


def make_data(data: Path, rounds: int = 2, per_site: int = 2) -> list[index.IndexRecord]:
    recs = []
    for r in range(1, rounds + 1):
        for s in SITES.sites:
            for k in range(1, (per_site if s.kind == "monitored" else 1) + 1):
                slot = Slot(f"r{r:02d}", s.id, s.kind, k)
                rec = record(slot, n_packets=60 + k)
                write_trace(trace_file(data, rec), trace(rec.n_packets))
                index.append(index.index_path(data), rec)
                recs.append(rec)
    bad = record(Slot("r01", "bb", "monitored", 1), attempt=1, status="quarantined", n_packets=3)
    write_trace(trace_file(data, bad, "quarantine"), trace(3))
    index.append(index.index_path(data), bad)
    return [*recs, bad]


def test_report_counts_and_criteria(tmp_path: Path) -> None:
    make_data(tmp_path)
    rep, recs = build_report(tmp_path, "m0", None, SITES, min_ok=4)
    assert rep["totals"] == {
        "attempts": 11,
        "ok": 10,
        "quarantined": 1,
        "ok_monitored": 8,
        "ok_unmonitored": 2,
        "packets_in_ok_traces": 2 * (2 * (61 + 62) + 61),
    }
    assert rep["quarantine_reasons"] == {"too_small": 1}
    aa = next(x for x in rep["sites"] if x["site_id"] == "aa")
    assert aa["ok_per_round"] == {"r01": 2, "r02": 2}
    c = rep["criteria"]
    assert c["monitored_sites_meeting_min_ok"] == 2 and c["monitored_sites_in_every_round"] == 2
    assert c["unmonitored_sites_with_traces"] == 1 and c["met"] is True
    assert rep["integrity"]["ok_files_missing"] == 0
    assert rep["integrity"]["quarantine_files_present"] == 1
    assert len(rep["data_hash"]) == 64
    rep5, _ = build_report(tmp_path, "m0", None, SITES, min_ok=5)
    assert rep5["criteria"]["met"] is False


def test_report_detects_integrity_problems(tmp_path: Path) -> None:
    recs = make_data(tmp_path)
    trace_file(tmp_path, recs[0]).unlink()
    write_trace(trace_file(tmp_path, recs[1]), trace(5))  # row count != index n_packets
    orphan = record(Slot("r01", "aa", "monitored", 9))
    write_trace(trace_file(tmp_path, orphan), trace(70))  # file without an index line
    with pytest.raises(FileNotFoundError):  # the hash needs every OK file
        build_report(tmp_path, "m0", None, SITES, min_ok=1)
    write_trace(trace_file(tmp_path, recs[0]), trace(recs[0].n_packets))
    rep, _ = build_report(tmp_path, "m0", None, SITES, min_ok=1)
    assert rep["integrity"]["ok_row_count_mismatch"] == 1
    assert rep["integrity"]["orphan_trace_files"] == 1
    assert rep["criteria"]["met"] is False


def test_figures_are_written(tmp_path: Path) -> None:
    make_data(tmp_path)
    rep, recs = build_report(tmp_path, "m0", None, SITES, min_ok=1)
    paths = figures(rep, recs, tmp_path / "out", "m0")
    assert len(paths) == 4 and all(Path(p).stat().st_size > 1000 for p in paths)


def test_pack_unpack_round_trip(tmp_path: Path) -> None:
    src, dst = tmp_path / "src", tmp_path / "dst"
    recs = make_data(src)
    res = pack(src, "m0", "home-wifi", src / "archives", date="20261213")
    archive = Path(res["archive"])
    assert archive.name == "cipherpeek-data-m0-home-wifi-20261213.tar.zst"
    assert res["files"] == len(recs) and res["index_lines"] == len(recs)
    # A standard .tar.zst: the sha256 file checks with shasum and the system tar lists it.
    check = subprocess.run(
        ["shasum", "-a", "256", "-c", archive.name + ".sha256"],
        cwd=archive.parent,
        capture_output=True,
    )
    assert check.returncode == 0, check.stdout + check.stderr
    out = unpack(archive, dst)
    assert out["files_written"] == len(recs) and out["index_lines_merged"] == len(recs)
    assert index.read(index.index_path(dst)) == index.read(index.index_path(src))
    rep_src, _ = build_report(src, "m0", None, SITES, 1)
    rep_dst, _ = build_report(dst, "m0", None, SITES, 1)
    assert rep_src["data_hash"] == rep_dst["data_hash"]
    again = unpack(archive, dst)  # idempotent
    assert again["files_written"] == 0 and again["index_lines_merged"] == 0


def test_unpack_rejects_a_corrupt_archive(tmp_path: Path) -> None:
    make_data(tmp_path)
    archive = Path(pack(tmp_path, "m0", "home-wifi", tmp_path / "archives", date="d1")["archive"])
    with archive.open("ab") as fh:
        fh.write(b"x")
    with pytest.raises(SystemExit, match="sha256 mismatch"):
        unpack(archive, tmp_path / "dst")


def test_unpack_rejects_unsafe_members(tmp_path: Path) -> None:
    archive = tmp_path / "evil.tar.zst"
    with (
        pa.CompressedOutputStream(str(archive), "zstd") as raw,
        tarfile.open(fileobj=raw, mode="w|") as tar,
    ):
        p = tmp_path / "x.txt"
        p.write_text("x")
        tar.add(p, arcname="../../etc/x.txt")
    from cipherpeek.collector.pack import sha256_file

    (tmp_path / "evil.tar.zst.sha256").write_text(f"{sha256_file(archive)}  evil.tar.zst\n")
    with pytest.raises(SystemExit, match="unsafe"):
        unpack(archive, tmp_path / "dst")
