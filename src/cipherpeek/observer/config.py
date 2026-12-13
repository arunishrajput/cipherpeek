"""Schema for `configs/observer.yaml`. Fields have no defaults: the YAML file is the only source of
tunables, and a missing or misspelled key is an error."""

from pathlib import Path

from pydantic import Field, PositiveFloat, PositiveInt, model_validator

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


class ModelChoice(StrictModel):
    """One (mode_tag, attacker, algo) entry of configs/live.yaml."""

    mode_tag: str
    attacker: str
    algo: str


class InferenceConfig(StrictModel):
    default_model: ModelChoice


class ReplayConfig(StrictModel):
    gap_s: PositiveFloat
    speed: PositiveFloat
    max_speed: PositiveFloat
    playlist_dir: Path  # relative paths resolve from the repo root


class ObserverConfig(StrictModel):
    capture: CaptureConfig
    segmenter: SegmenterConfig
    service: ServiceConfig
    inference: InferenceConfig
    replay: ReplayConfig

    @model_validator(mode="after")
    def _replay_gap_cuts_every_trace(self) -> "ObserverConfig":
        if self.replay.gap_s <= self.segmenter.idle_gap_s:
            raise ValueError("replay.gap_s must exceed segmenter.idle_gap_s")
        if self.replay.speed > self.replay.max_speed:
            raise ValueError("replay.speed must not exceed replay.max_speed")
        return self


def load_observer_config(path: str | Path | None = None) -> ObserverConfig:
    return ObserverConfig.model_validate(load_yaml(path or "observer"))
