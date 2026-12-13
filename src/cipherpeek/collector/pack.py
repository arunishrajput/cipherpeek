"""Pack and restore datasets (task 3.11, DATASET.md §9, ADR-010).

`pack` writes `data/archives/cipherpeek-data-<tag>-<env>-<YYYYMMDD>.tar.zst` plus `<archive>.sha256`
(`shasum -a 256 -c` format). The archive holds exactly the trace files the selected index lines
reference (OK traces under traces/, rejected ones under quarantine/), those index lines as
`index-<tag>-<env>.jsonl`, any defense configs for the tag, and a MANIFEST.json. zstd comes from
pyarrow (no extra dependency); the result is a standard .tar.zst (`tar -tf` lists it).

`unpack` verifies the sha256, refuses members outside those areas, extracts into a data dir
without overwriting different files, and merges the index lines into `<data>/index.jsonl`,
skipping trace ids already present.
"""

import datetime as dt
import hashlib
import io
import json
import tarfile
from pathlib import Path, PurePosixPath
from typing import Any

import pyarrow as pa

from cipherpeek.collector import index
from cipherpeek.collector.report import trace_file
from cipherpeek.common.provenance import git_sha, utc_now

ALLOWED_TOP = ("traces", "quarantine", "defense_configs")
MANIFEST = "MANIFEST.json"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def archive_name(mode_tag: str, env: str, date: str) -> str:
    return f"cipherpeek-data-{mode_tag}-{env}-{date}.tar.zst"


def pack(
    data: Path, mode_tag: str, env: str, out_dir: Path, date: str | None = None
) -> dict[str, Any]:
    recs = index.select(index.read(index.index_path(data)), mode_tag=mode_tag, env=env)
    if not recs:
        raise SystemExit(f"no index lines for mode tag {mode_tag!r}, env {env!r}")
    date = date or dt.datetime.now(dt.UTC).strftime("%Y%m%d")
    files: list[tuple[Path, str]] = []
    for r in recs:
        area = "traces" if r.status == "ok" else "quarantine"
        f = trace_file(data, r, area)
        if f.exists():
            files.append((f, f.relative_to(data).as_posix()))
        elif r.status == "ok":
            raise SystemExit(f"OK trace {r.trace_id} has no file at {f}: run `data report`")
    dc_dir = data / "defense_configs"
    defense = sorted({r.defense_config_id for r in recs if r.defense_config_id})
    files += [(dc_dir / f"{c}.json", f"defense_configs/{c}.json") for c in defense]
    index_name = f"index-{mode_tag}-{env}.jsonl"
    index_blob = "".join(r.model_dump_json() + "\n" for r in recs).encode()
    manifest = {
        "mode_tag": mode_tag,
        "env": env,
        "created_at": utc_now(),
        "git_sha": git_sha(),
        "index_lines": len(recs),
        "ok": sum(1 for r in recs if r.status == "ok"),
        "quarantined": sum(1 for r in recs if r.status != "ok"),
        "files": len(files),
        "rounds": sorted({r.round_id for r in recs}),
        "sites": sorted({r.site_id for r in recs}),
        "index_file": index_name,
        "index_sha256": hashlib.sha256(index_blob).hexdigest(),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    archive = out_dir / archive_name(mode_tag, env, date)
    tmp = archive.with_suffix(".tmp")
    with (
        pa.CompressedOutputStream(str(tmp), "zstd") as raw,
        tarfile.open(fileobj=raw, mode="w|") as tar,
    ):
        for name, blob in (
            (MANIFEST, json.dumps(manifest, indent=2).encode()),
            (index_name, index_blob),
        ):
            info = tarfile.TarInfo(name)
            info.size, info.mtime, info.mode = len(blob), int(dt.datetime.now().timestamp()), 0o644
            tar.addfile(info, io.BytesIO(blob))
        for src, arc in sorted(files, key=lambda x: x[1]):
            tar.add(src, arcname=arc, recursive=False)
    tmp.replace(archive)
    digest = sha256_file(archive)
    sha_path = archive.with_name(archive.name + ".sha256")
    sha_path.write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
    return {
        **manifest,
        "archive": str(archive),
        "sha256_file": str(sha_path),
        "sha256": digest,
        "archive_bytes": archive.stat().st_size,
    }


def _safe_member(m: tarfile.TarInfo) -> PurePosixPath:
    p = PurePosixPath(m.name)
    if p.is_absolute() or ".." in p.parts or not (m.isfile() or m.isdir()):
        raise SystemExit(f"refusing unsafe archive member {m.name!r}")
    top = p.parts[0]
    if len(p.parts) == 1 and (
        top == MANIFEST or (top.startswith("index-") and top.endswith(".jsonl"))
    ):
        return p
    if top not in ALLOWED_TOP:
        raise SystemExit(f"refusing unexpected archive member {m.name!r}")
    return p


def unpack(archive: Path, data: Path) -> dict[str, Any]:
    sha_path = archive.with_name(archive.name + ".sha256")
    if not sha_path.exists():
        raise SystemExit(f"missing {sha_path.name}: download it with the archive")
    want = sha_path.read_text(encoding="utf-8").split()[0]
    got = sha256_file(archive)
    if got != want:
        raise SystemExit(f"sha256 mismatch for {archive.name}: {got} != {want}")
    written = identical = 0
    manifest: dict[str, Any] = {}
    index_lines: list[index.IndexRecord] = []
    with (
        pa.CompressedInputStream(str(archive), "zstd") as raw,
        tarfile.open(fileobj=raw, mode="r|") as tar,
    ):
        for m in tar:
            p = _safe_member(m)
            if m.isdir():
                continue
            fh = tar.extractfile(m)
            assert fh is not None
            blob = fh.read()
            if p.name == MANIFEST and len(p.parts) == 1:
                manifest = json.loads(blob)
                continue
            if len(p.parts) == 1:  # the index lines
                index_lines = [
                    index.IndexRecord.model_validate_json(line)
                    for line in blob.decode().splitlines()
                    if line
                ]
                continue
            dst = data / Path(*p.parts)
            if dst.exists():
                if dst.read_bytes() != blob:
                    raise SystemExit(f"{dst} exists with different content: not overwriting")
                identical += 1
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(blob)
            written += 1
    ipath = index.index_path(data)
    known = {r.trace_id for r in index.read(ipath)}
    merged = 0
    for r in index_lines:
        if r.trace_id not in known:
            index.append(ipath, r)
            known.add(r.trace_id)
            merged += 1
    if manifest and manifest.get("index_lines") != len(index_lines):
        raise SystemExit("archive index lines do not match its manifest")
    return {
        "archive": archive.name,
        "sha256": got,
        "files_written": written,
        "files_identical": identical,
        "index_lines": len(index_lines),
        "index_lines_merged": merged,
        "manifest": manifest,
    }
