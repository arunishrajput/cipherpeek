"""YAML config loading. Each subpackage owns the pydantic schema for its own file in `configs/`."""

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict

from cipherpeek.common.paths import configs_dir


def load_yaml(name_or_path: str | Path) -> dict[str, Any]:
    """Load `configs/<name>.yaml`, or an explicit path to a YAML file."""
    p = Path(name_or_path)
    if p.suffix not in (".yaml", ".yml"):
        p = configs_dir() / f"{name_or_path}.yaml"
    with p.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"{p}: expected a YAML mapping at the top level")
    return data


class StrictModel(BaseModel):
    """Base for config schemas: unknown keys are errors and loaded configs are immutable."""

    model_config = ConfigDict(extra="forbid", frozen=True)
