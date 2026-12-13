"""A synthetic, learnable dataset on disk (index lines + trace files) for model/eval unit tests.

Each site gets its own packet count, outgoing share and size profile, plus noise, so a classifier
can separate the sites without any real data.
"""

import uuid
from pathlib import Path
from typing import Any

import numpy as np

from cipherpeek.common import index
from cipherpeek.common.index import IndexRecord
from cipherpeek.common.schema import TRACE_DTYPE
from cipherpeek.common.tracestore import write_trace

SEG = "1-test"


def site_trace(rng: np.random.Generator, k: int, noise: float = 0.1) -> np.ndarray:
    n = max(50, int((80 + 35 * k) * (1 + noise * rng.standard_normal())))
    tr = np.empty(n, dtype=TRACE_DTYPE)
    tr["t"] = np.concatenate([[0.0], np.cumsum(rng.exponential(0.002 * (1 + k % 3), n - 1))])
    p_out = 0.15 + 0.04 * (k % 6)
    tr["direction"] = rng.choice([1, -1], size=n, p=[p_out, 1 - p_out])
    base = 200 + 90 * (k % 7)
    tr["length"] = np.clip(rng.normal(base, 150, size=n), 1, 1448).astype(np.int32)
    tr["length"][tr["direction"] == -1] = np.clip(
        tr["length"][tr["direction"] == -1] + 600, 1, 1448
    )
    return tr


def record(**kw: Any) -> IndexRecord:
    base: dict[str, Any] = {
        "trace_id": uuid.uuid4().hex,
        "site_id": "s00",
        "kind": "monitored",
        "mode_tag": "m0",
        "mode": 0,
        "defense_config_id": None,
        "round_id": "r01",
        "slot": 1,
        "attempt": 1,
        "env": "test-env",
        "collected_at": "2026-12-13T10:00:00+00:00",
        "status": "ok",
        "reject_reason": None,
        "flags": [],
        "n_packets": 0,
        "bytes_out": 0,
        "bytes_in": 0,
        "duration_s": 1.0,
        "cap_hit": False,
        "end_reason": "gap",
        "page_load_ms": 1000.0,
        "load_event_s": 1.0,
        "start_offset_s": 0.01,
        "http_status": 200,
        "final_host_ok": True,
        "nav_error": None,
        "captcha": False,
        "consent": False,
        "chromium_version": "160.0.0.0",
        "collector_version": "1-test",
        "segmenter_version": SEG,
        "tunnel_counters": {},
        "shaping_delay_ms": None,
        "visit_s": 5.0,
    }
    base.update(kw)
    return IndexRecord(**base)


def make_dataset(
    data: Path,
    n_monitored: int = 4,
    n_unmonitored: int = 5,
    rounds: int = 5,
    visits: int = 4,
    unmon_visits: int = 2,
    seed: int = 0,
    env: str = "test-env",
    segmenter_version: str = SEG,
    mode_tag: str = "m0",
    pad_to: tuple[int, ...] | None = None,
) -> list[IndexRecord]:
    """Write a dataset into `data`; returns the OK records (plus one quarantined line on disk).
    `pad_to` imitates Mode 1: every length rounded up to the next of these sizes, and tunnel
    counters whose wire bytes exceed the real ones by the padding."""
    rng = np.random.default_rng(seed)
    recs: list[IndexRecord] = []
    ipath = index.index_path(data)
    ipath.parent.mkdir(parents=True, exist_ok=True)
    sites = [(f"s{k:02d}", "monitored", k) for k in range(n_monitored)]
    sites += [(f"u{k:02d}", "unmonitored", 100 + k) for k in range(n_unmonitored)]
    with ipath.open("a", encoding="utf-8") as fh:
        for r in range(1, rounds + 1):
            for site_id, kind, k in sites:
                for v in range(1, (visits if kind == "monitored" else unmon_visits) + 1):
                    tr = site_trace(rng, k)
                    real = int(tr["length"].sum())
                    if pad_to is not None:
                        b = np.array(pad_to)
                        tr["length"] = b[np.searchsorted(b, tr["length"])]
                    wire = int(tr["length"].sum())
                    rec = record(
                        mode_tag=mode_tag,
                        mode=0 if pad_to is None else 1,
                        defense_config_id=None if pad_to is None else mode_tag.split("-")[-1],
                        tunnel_counters={
                            "up_real": real // 4,
                            "up_wire": real // 4 + (wire - real) // 4,
                            "down_real": real - real // 4,
                            "down_wire": wire - real // 4 - (wire - real) // 4,
                        },
                        site_id=site_id,
                        kind=kind,
                        round_id=f"r{r:02d}",
                        slot=v,
                        env=env,
                        n_packets=len(tr),
                        bytes_out=int(tr["length"][tr["direction"] == 1].sum()),
                        bytes_in=int(tr["length"][tr["direction"] == -1].sum()),
                        segmenter_version=segmenter_version,
                    )
                    write_trace(index.trace_file(data, rec), tr)
                    fh.write(rec.model_dump_json() + "\n")
                    recs.append(rec)
        bad = record(site_id="s00", status="quarantined", reject_reason="too_small", env=env)
        fh.write(bad.model_dump_json() + "\n")
    return recs


def small_models_config(n_jobs: int = 1, n_iter: int = 2):
    """configs/models.yaml with a tiny search, for fast tests."""
    from cipherpeek.models.config import ModelsConfig, load_models_config

    base = load_models_config().model_dump()
    base["search"].update(n_iter=n_iter, n_jobs=n_jobs)
    base["algos"] = {
        "rf": {"fixed": {"n_jobs": 1}, "space": {"n_estimators": [10, 20], "max_depth": [None, 4]}},
        "xgb": {
            "fixed": {"n_jobs": 1, "tree_method": "hist"},
            "space": {"n_estimators": [10, 20], "max_depth": [2, 3]},
        },
    }
    return ModelsConfig.model_validate(base)
