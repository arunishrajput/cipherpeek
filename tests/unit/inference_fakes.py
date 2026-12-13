"""Observer test helpers: a small observer config, a tiny trained model registry (rf + xgb, final +
early, on the synthetic dataset) and a fake capture source."""

import asyncio
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

from model_fakes import make_dataset, small_models_config

from cipherpeek.capture import CaptureStats
from cipherpeek.common.index import IndexRecord
from cipherpeek.common.schema import PacketEvent
from cipherpeek.models import registry
from cipherpeek.models.dataset import Selector
from cipherpeek.models.train import live_entries, train
from cipherpeek.observer.config import ObserverConfig, load_observer_config
from cipherpeek.observer.inference import ModelBank, ModelKey
from cipherpeek.observer.segmenter import segmenter_version

BASE = load_observer_config()
RF = ModelKey("m0", "baseline", "rf")
XGB = ModelKey("m0", "baseline", "xgb")


def obs_cfg(tmp: Path, **segmenter: object) -> ObserverConfig:
    """Production segmenter caps with a 1 s idle gap (fast tests); no tick lag."""
    seg = BASE.segmenter.model_copy(update={"idle_gap_s": 1.0} | segmenter)
    svc = BASE.service.model_copy(update={"data_dir": tmp / "data", "tick_lag_s": 0.0})
    rep = BASE.replay.model_copy(update={"gap_s": 1.5, "playlist_dir": tmp / "playlists"})
    return BASE.model_copy(update={"segmenter": seg, "service": svc, "replay": rep})


@dataclass(frozen=True)
class Registry:
    root: Path  # models
    data: Path  # the synthetic dataset (index + traces)
    live: registry.LiveConfig
    records: list[IndexRecord]
    segmenter_version: str

    def bank(self, default: ModelKey = RF) -> ModelBank:
        return ModelBank.load(self.live, self.segmenter_version, default, self.root)


def build_registry(tmp: Path, cfg: ObserverConfig) -> Registry:
    seg = segmenter_version(cfg.segmenter)
    data = tmp / "data"
    recs = make_dataset(
        data, n_monitored=3, n_unmonitored=5, rounds=5, visits=2, segmenter_version=seg
    )
    metas = train(
        Selector("test-env", "m0", ("monitored", "unmonitored")),
        ["rf", "xgb"],
        small_models_config(),
        data=data,
        cache=tmp / "cache",
        root=tmp / "models",
    )
    live = registry.LiveConfig(models=tuple(live_entries(metas)))
    return Registry(tmp / "models", data, live, recs, seg)


class FakeSource:
    def __init__(self) -> None:
        self.stats = CaptureStats()
        self.capturing = False
        self.failed = False
        self.iface: str | None = None
        self.started_at: float | None = None
        self.queue: asyncio.Queue[PacketEvent | None] = asyncio.Queue()

    async def start(self) -> None:
        self.capturing, self.iface, self.started_at = True, "fake0", time.time()

    async def close(self) -> None:
        self.capturing = False

    async def _iter(self) -> AsyncIterator[PacketEvent]:
        while (e := await self.queue.get()) is not None:
            self.stats.last_packet_t = e.t
            yield e

    def __aiter__(self) -> AsyncIterator[PacketEvent]:
        return self._iter()
