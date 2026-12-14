"""Schema of `configs/demo.yaml`: the demo's acts (dashboard act buttons, task 11.5) and the
replay playlist of each act (task 11.3). Operator side only."""

from pathlib import Path
from typing import Literal

from pydantic import Field, PositiveInt, model_validator

from cipherpeek.common.config import StrictModel, load_yaml


class Act(StrictModel):
    id: str
    label: str
    title: str
    mode: int = Field(ge=0, le=2)
    mode_tag: str
    attacker: Literal["baseline", "aware"]
    playlist: str


class PlaylistSpec(StrictModel):
    mode_tag: str
    kinds: tuple[str, ...]
    sites: tuple[str, ...]


class Playlists(StrictModel):
    env: str
    per_site: PositiveInt
    seed: int
    items: dict[str, PlaylistSpec]


class DemoConfig(StrictModel):
    algo: str
    acts: tuple[Act, ...]
    playlists: Playlists

    @model_validator(mode="after")
    def _consistent(self) -> "DemoConfig":
        ids = [a.id for a in self.acts]
        if len(set(ids)) != len(ids):
            raise ValueError("act ids must be unique")
        for a in self.acts:
            if a.playlist not in self.playlists.items:
                raise ValueError(f"act {a.id}: playlist {a.playlist!r} is not defined")
            if (a.mode == 0) != (a.mode_tag == "m0") or not a.mode_tag.startswith(f"m{a.mode}"):
                raise ValueError(f"act {a.id}: mode_tag {a.mode_tag!r} is not a Mode {a.mode} tag")
            if a.mode == 0 and a.attacker == "aware":
                raise ValueError(f"act {a.id}: Mode 0 has no separate defense-aware model")
        return self

    def act(self, act_id: str) -> Act:
        for a in self.acts:
            if a.id == act_id:
                return a
        raise KeyError(act_id)


def load_demo_config(path: Path | None = None) -> DemoConfig:
    return DemoConfig.model_validate(load_yaml(path or "demo"))
