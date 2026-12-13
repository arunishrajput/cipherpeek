"""THREAT_MODEL §6: results JSON, the live mapping, model metadata, model files, feature caches
and the Mode 2 sets/template books contain no hostnames or URLs. Site *labels* (short ids without
dots) are allowed, e.g. in label-indexed metrics. The forbidden hostnames are every host in
configs/sites.yaml (URLs, final_hosts, spares), with and without "www.". Never weaken this test
(CLAUDE.md rule 1).

Artifacts (gitignored) are scanned when present on this machine; committed results always are.
Text files are scanned for hostnames and URL patterns. Parquet files are scanned on their decoded
text (schema, metadata, string columns), since compressed bytes say nothing. Model pickles
(joblib, uncompressed) are scanned raw for hostnames; the short URL patterns are left out there
because they occur by chance in binary data.
"""

import json
from pathlib import Path
from urllib.parse import urlparse

import pyarrow.parquet as pq
import pytest
import yaml

from cipherpeek.common.paths import artifacts_dir, configs_dir, results_dir

pytestmark = pytest.mark.threat_model

GENERIC = ("://", "www.")


def forbidden_hosts() -> set[str]:
    cfg = yaml.safe_load((configs_dir() / "sites.yaml").read_text(encoding="utf-8"))
    hosts: set[str] = set()
    for site in [*cfg.get("sites", []), *(cfg.get("spares") or [])]:
        names = [urlparse(site["url"]).hostname or "", *site.get("final_hosts", [])]
        for h in names:
            h = h.lower()
            hosts.add(h)
            hosts.add(h.removeprefix("www."))
    hosts.discard("")
    return hosts


def site_labels() -> list[str]:
    cfg = yaml.safe_load((configs_dir() / "sites.yaml").read_text(encoding="utf-8"))
    return [s["id"] for s in [*cfg.get("sites", []), *(cfg.get("spares") or [])]]


def scan(data: bytes, hosts: set[str], generic: bool = True) -> list[str]:
    low = data.lower()
    hits = [h for h in sorted(hosts) if h.encode() in low]
    return hits + ([g for g in GENERIC if g.encode() in low] if generic else [])


def parquet_text(path: Path) -> bytes:
    table = pq.read_table(path)
    parts = [*table.schema.names, str(pq.read_metadata(path).metadata)]
    for name in table.schema.names:
        col = table.column(name)
        if str(col.type) in ("string", "large_string"):
            parts += [str(v) for v in col.to_pylist()]
    return "\n".join(parts).encode()


def scan_file(path: Path, hosts: set[str]) -> list[str]:
    if path.suffix == ".parquet":
        return scan(parquet_text(path), hosts)
    if path.suffix == ".joblib":
        return scan(path.read_bytes(), hosts, generic=False)
    return scan(path.read_bytes(), hosts)


def files() -> list[Path]:
    out = sorted(results_dir().rglob("*.json"))
    live = configs_dir() / "live.yaml"
    if live.exists():
        out.append(live)
    models = artifacts_dir() / "models"
    if models.exists():
        out += sorted(models.rglob("meta.json")) + sorted(models.rglob("*.joblib"))
    feats = artifacts_dir() / "features"
    if feats.exists():
        out += sorted(feats.rglob("*.parquet"))
    mode2 = artifacts_dir() / "mode2"  # P8: anonymity sets and template books
    if mode2.exists():
        out += sorted(mode2.rglob("*.json"))
    return out


def test_the_host_list_is_real_and_labels_are_not_hosts() -> None:
    hosts = forbidden_hosts()
    assert len(hosts) >= 20  # every configured site contributes
    for label in site_labels():
        assert "." not in label and label.lower() not in hosts, label


def test_scanner_catches_hosts_and_urls() -> None:
    hosts = forbidden_hosts()
    some = sorted(hosts)[0]
    assert scan(json.dumps({"x": f"visited {some.upper()}"}).encode(), hosts) == [some]
    assert scan(b'{"u": "https://example.test/"}', hosts) == ["://"]
    assert scan(json.dumps({"label": site_labels()[0], "bytes.in": 1}).encode(), hosts) == []


def test_results_and_artifacts_contain_no_hosts_or_urls() -> None:
    hosts = forbidden_hosts()
    scanned = files()
    assert any(p.suffix == ".json" for p in scanned), "no results JSON found to scan"
    bad = {str(p): hits for p in scanned if (hits := scan_file(p, hosts))}
    assert not bad, bad
