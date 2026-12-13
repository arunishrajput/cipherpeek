"""Inference latency microbenchmark (task 4.9, EXPERIMENTS §3.5) → results/perf/.

For every model in configs/live.yaml: per stored trace, the time to (truncate +) extract features
and run predict_proba on that one trace, after a warm-up. Models run as live will run them
(single-threaded, one trace at a time). This is the model's share of the live latency only:
NFR-1's end-to-end figure (segment cutoff → prediction on the WebSocket) is measured in P5.
"""

import os
import platform
import time
from pathlib import Path
from typing import Any

import numpy as np

from cipherpeek.common import index
from cipherpeek.common.paths import data_dir, results_dir
from cipherpeek.common.provenance import write_json
from cipherpeek.common.tracestore import read_trace
from cipherpeek.eval.config import LatencyConfig
from cipherpeek.eval.harness import provenance, rel
from cipherpeek.features import tabular
from cipherpeek.models import registry
from cipherpeek.models.config import ModelsConfig
from cipherpeek.models.dataset import load, select_records


def _stats(ms: list[float]) -> dict[str, float]:
    a = np.asarray(ms)
    return {
        "p50": float(np.percentile(a, 50)),
        "p95": float(np.percentile(a, 95)),
        "max": float(a.max()),
        "mean": float(a.mean()),
    }


def machine() -> dict[str, Any]:
    """What ran the benchmark (no host names)."""
    return {
        "system": platform.system(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "cpu_count": os.cpu_count(),
    }


def time_model(model: Any, traces: list[np.ndarray], n: int | None, warmup: int) -> dict:
    def once(tr: np.ndarray) -> tuple[float, float]:
        t0 = time.perf_counter()
        x = tabular.extract(tabular.truncate(tr, n) if n else tr)
        t1 = time.perf_counter()
        model.predict_proba(x[None, :])
        t2 = time.perf_counter()
        return (t1 - t0) * 1e3, (t2 - t1) * 1e3

    for tr in traces[:warmup]:
        once(tr)
    ext, pred = zip(*(once(tr) for tr in traces), strict=True)
    total = [a + b for a, b in zip(ext, pred, strict=True)]
    return {
        "n_traces": len(traces),
        "total_ms": _stats(total),
        "extract_ms": _stats(list(ext)),
        "predict_ms": _stats(list(pred)),
    }


def run(
    cfg: LatencyConfig,
    mcfg: ModelsConfig,
    out: Path | None = None,
    data: Path | None = None,
    live_path: Path | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    data = data or data_dir()
    out = out or results_dir() / "perf" / "inference_latency.json"
    sel = cfg.selector.selector()
    d = load(sel, data=data)
    traces = [read_trace(index.trace_file(data, r)) for r in select_records(data, sel)]
    live = registry.load_live_config(live_path)
    rows = []
    for e in live.models:
        if e.mode_tag != sel.mode_tag:
            continue
        for stage in ("final", "early"):
            model_id = getattr(e, stage)
            model, meta = registry.load(model_id, d.segmenter_version, root=root)
            rows.append(
                {
                    "model_id": model_id,
                    "algo": meta["algo"],
                    "stage": stage,
                    "truncate_n": meta["truncate_n"],
                    **time_model(model, traces, meta["truncate_n"], cfg.warmup),
                }
            )
    if not rows:
        raise ValueError(f"configs/live.yaml has no models for mode tag {sel.mode_tag!r}")
    report = {
        "provenance": provenance("latency", d, mcfg),
        "what": "per trace: (truncate +) feature extraction + predict_proba on that one trace, "
        "single-threaded, warm; excludes capture, segmentation and WebSocket delivery (P5 "
        "measures end to end)",
        "warmup_traces": cfg.warmup,
        "machine": machine(),
        "models": rows,
    }
    write_json(out, report)
    report["file"] = rel(out)
    return report
