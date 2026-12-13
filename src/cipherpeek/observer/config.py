"""Schema for `configs/observer.yaml`. Fields have no defaults: the YAML file is the only source of
tunables, and a missing or misspelled key is an error."""

from pathlib import Path

from pydantic import Field

from cipherpeek.capture.config import CaptureConfig
from cipherpeek.common.config import StrictModel, load_yaml
from cipherpeek.observer.segmenter import SegmenterConfig


class ServiceConfig(StrictModel):
    host: str
    port: int = Field(ge=1, le=65535)
    data_dir: Path  # trace files are written under it (relative paths resolve from the repo root)


class ObserverConfig(StrictModel):
    capture: CaptureConfig
    segmenter: SegmenterConfig
    service: ServiceConfig


def load_observer_config(path: str | Path | None = None) -> ObserverConfig:
    return ObserverConfig.model_validate(load_yaml(path or "observer"))
