"""Schema of `configs/preflight.yaml` (thresholds, timeouts and what to load; no results)."""

from pathlib import Path
from typing import Literal

from pydantic import Field, PositiveFloat, PositiveInt

from cipherpeek.common.config import StrictModel, load_yaml

Profile = Literal["live", "replay", "host"]
PROFILES: tuple[Profile, ...] = ("live", "replay", "host")


class Compose(StrictModel):
    file: str
    services: tuple[str, ...]
    timeout_s: PositiveFloat


class Egress(StrictModel):
    url: str
    timeout_s: PositiveFloat


class Capture(StrictModel):
    mtu: PositiveInt
    offloads_off: tuple[str, ...]
    ends: tuple[str, ...]


class Disk(StrictModel):
    min_free_gb: PositiveFloat


class Playlists(StrictModel):
    required: tuple[str, ...]
    check: str
    speed: PositiveFloat
    timeout_s: PositiveFloat


class LoadSpec(StrictModel):
    mode: int = Field(ge=0, le=2)
    attacker: Literal["baseline", "aware"]
    timeout_s: PositiveFloat


class Reset(StrictModel):
    mode: int = Field(ge=0, le=2)
    attacker: Literal["baseline", "aware"]


class LoadPlan(StrictModel):
    site: str
    algo: str
    modes: tuple[LoadSpec, ...]
    switch_timeout_s: PositiveFloat
    final_grace_s: PositiveFloat
    reset: Reset


class Console(StrictModel):
    ws_timeout_s: PositiveFloat


class Results(StrictModel):
    required: tuple[str, ...]


class PreflightConfig(StrictModel):
    compose: Compose
    egress: Egress
    capture: Capture
    disk: Disk
    playlists: Playlists
    test_loads: LoadPlan
    console: Console
    results: Results


def load_preflight_config(path: Path | None = None) -> PreflightConfig:
    return PreflightConfig.model_validate(load_yaml(path or "preflight"))
