"""Schema for `configs/observer.yaml`. Fields have no defaults: the YAML file is the only source of
tunables, and a missing or misspelled key is an error."""

from pathlib import Path

from pydantic import Field, PositiveFloat, PositiveInt

from cipherpeek.capture.config import CaptureConfig
from cipherpeek.common.config import StrictModel, load_yaml
from cipherpeek.observer.segmenter import SegmenterConfig


class ServiceConfig(StrictModel):
    host: str
    port: int = Field(ge=1, le=65535)
    data_dir: Path  # trace files are written under it (relative paths resolve from the repo root)
    tick_interval_s: PositiveFloat
    tick_lag_s: float = Field(ge=0)
    ws_batch_interval_s: PositiveFloat
    ws_batch_max_events: PositiveInt
    ws_client_queue_max: PositiveInt
    record_timeout_max_s: PositiveFloat
    record_history_max: PositiveInt


class ObserverConfig(StrictModel):
    capture: CaptureConfig
    segmenter: SegmenterConfig
    service: ServiceConfig


def load_observer_config(path: str | Path | None = None) -> ObserverConfig:
    return ObserverConfig.model_validate(load_yaml(path or "observer"))
