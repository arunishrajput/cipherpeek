"""Factories for collector unit tests: index records, visit outcomes and a stack-free session."""

import time
from pathlib import Path
from typing import Any

from cipherpeek.collector.config import SitesConfig, load_collector_config
from cipherpeek.collector.index import IndexRecord
from cipherpeek.collector.plan import Slot
from cipherpeek.collector.run import Session
from cipherpeek.collector.visit import Segmenter, VisitOutcome, new_trace_id
from cipherpeek.common.tracestore import trace_path


def record(slot: Slot, attempt: int = 1, status: str = "ok", **kw: Any) -> IndexRecord:
    base: dict[str, Any] = {
        "trace_id": new_trace_id(),
        "site_id": slot.site_id,
        "kind": slot.kind,
        "mode_tag": "m0",
        "mode": 0,
        "defense_config_id": None,
        "round_id": slot.round_id,
        "slot": slot.slot,
        "attempt": attempt,
        "env": "home-wifi",
        "collected_at": "2026-12-13T10:00:00+00:00",
        "status": status,
        "reject_reason": None if status == "ok" else "too_small",
        "flags": [],
        "n_packets": 500,
        "bytes_out": 20_000,
        "bytes_in": 400_000,
        "duration_s": 2.0,
        "cap_hit": False,
        "end_reason": "gap",
        "page_load_ms": 1500.0,
        "load_event_s": 1.5,
        "start_offset_s": 0.02,
        "http_status": 200,
        "final_host_ok": True,
        "nav_error": None,
        "captcha": False,
        "consent": False,
        "chromium_version": "160.0.8195.19",
        "collector_version": "1-test",
        "segmenter_version": "1-test",
        "tunnel_counters": {"up_real": 1, "up_wire": 1, "down_real": 2, "down_wire": 2},
        "shaping_delay_ms": None,
        "visit_s": 6.0,
    }
    base.update(kw)
    return IndexRecord(**base)


def outcome(site_id: str, round_id: str, ok: bool = True, mode_tag: str = "m0") -> VisitOutcome:
    """A visit that the quality rules pass (ok) or reject as too_small."""
    now = time.time()
    n = 500 if ok else 3
    return VisitOutcome(
        trace=trace_path("home-wifi", mode_tag, round_id, new_trace_id()),
        site_id=site_id,
        nav_error=None,
        http_status=200,
        final_host_ok=True,
        page_load_ms=1500.0,
        captcha=False,
        consent=False,
        t_launch=now,
        t_nav=now + 0.1,
        t_load=now + 1.6,
        t_close=now + 4.0,
        t_done=now + 4.1,
        state_at_close="done",
        record={
            "state": "done",
            "started_at": now + 0.12,
            "n_packets": n,
            "bytes_out": 100 * n,
            "bytes_in": 1000 * n,
            "duration_s": 1.6,
            "cap_hit": False,
            "end_reason": "gap",
            "segmenter_version": "1-test",
        },
        chromium_version="160.0.8195.19",
        tunnel_counters={"up_real": 1, "up_wire": 1, "down_real": 2, "down_wire": 2},
        reconnected=False,
        capture_drops=0,
        clock_offset_s=0.0,
    )


class FakeApis:
    """The tunnel client's mode API only (collect_run switches the tunnel into the tag's mode)."""

    def __init__(self, policies: dict | None = None) -> None:
        from cipherpeek.tunnel.config import load_tunnel_config
        from cipherpeek.tunnel.policies import build

        self.policies = policies or build(load_tunnel_config(), mode2=[])
        self.policy = self.policies[0]
        self.puts: list[int] = []

    @property
    def mode(self) -> int:
        return self.policy.mode

    def client_status(self) -> dict[str, Any]:
        p = self.policy
        return {"mode": p.mode, "config_id": p.config_id, "mode_tag": p.mode_tag, "synced": True}

    def set_mode(self, mode: int, config_id: str | None = None) -> dict[str, Any]:
        self.puts.append(mode)
        policy = self.policies.lookup(mode, config_id)
        assert policy is not None, (mode, config_id)
        self.policy = policy
        return self.client_status()


def session(sites: SitesConfig, data: Path, min_site_gap_s: float = 0.0) -> Session:
    cfg = load_collector_config()
    cfg = cfg.model_copy(
        update={"rounds": cfg.rounds.model_copy(update={"min_site_gap_s": min_site_gap_s})}
    )
    return Session(
        cfg=cfg,
        sites=sites,
        launcher=None,  # type: ignore[arg-type]  # the fake visit never launches
        apis=FakeApis(),  # type: ignore[arg-type]
        seg=Segmenter("1-test", 2.5),
        clock_offset_s=0.0,
        data=data,
        collector_version="1-test",
    )
