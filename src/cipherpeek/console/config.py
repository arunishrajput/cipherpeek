"""`configs/console.yaml` schema (ARCHITECTURE §14)."""

from pathlib import Path
from typing import Literal

from pydantic import Field, NonNegativeInt, PositiveFloat, PositiveInt

from cipherpeek.common.config import StrictModel, load_yaml


class Service(StrictModel):
    host: str
    port: PositiveInt
    dist_dir: str
    playlist_dir: str


class Endpoints(StrictModel):
    client_api: str
    exit_api: str
    observer_api: str
    observer_ws: str
    http_timeout_s: PositiveFloat


class Stream(StrictModel):
    ui_batch_interval_s: PositiveFloat
    ui_batch_max_events: PositiveInt
    status_interval_s: PositiveFloat
    ui_client_queue_max: PositiveInt
    history_s: PositiveFloat
    history_segments: NonNegativeInt
    reconnect_min_s: PositiveFloat
    reconnect_max_s: PositiveFloat
    close_burst_window_s: PositiveFloat


class Ui(StrictModel):
    waveform_window_s: PositiveFloat
    observer_rows: PositiveInt
    replay_speeds: tuple[PositiveFloat, ...]


class Gauges(StrictModel):
    page_load_baseline: str


ValueFormat = Literal["fixed3", "pct", "ms", "int", "count", "text", "yesno"]


class ResultValue(StrictModel):
    label: str
    pointer: str  # RFC 6901 JSON pointer into the card's file
    format: ValueFormat
    plus_minus: str | None = None  # pointer to a spread shown as "± x"
    of: str | None = None  # pointer to a total shown as "x of n" (format: count)


class ResultCard(StrictModel):
    id: str
    title: str
    json_path: str = Field(alias="json")  # `json` is a BaseModel method name
    images: tuple[str, ...]
    values: tuple[ResultValue, ...]


class Results(StrictModel):
    cards: tuple[ResultCard, ...]


class ConsoleConfig(StrictModel):
    service: Service
    endpoints: Endpoints
    stream: Stream
    ui: Ui
    gauges: Gauges
    results: Results


def load_console_config(path: Path | None = None) -> ConsoleConfig:
    return ConsoleConfig.model_validate(load_yaml(path or "console"))
