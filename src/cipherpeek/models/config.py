"""Schema of `configs/models.yaml` (algorithms, search spaces, seeds, early-prefix n)."""

from pathlib import Path
from typing import Any, Literal

from pydantic import field_validator

from cipherpeek.common.config import StrictModel, load_yaml

Algo = Literal["rf", "xgb"]
ALGOS: tuple[Algo, ...] = ("rf", "xgb")


class Seeds(StrictModel):
    cv: int
    search: int
    model: int


class SearchConfig(StrictModel):
    n_iter: int
    n_jobs: int
    closed_world_metric: Literal["top1"]
    open_world_metric: Literal["auprc"]

    @field_validator("n_iter")
    @classmethod
    def _positive(cls, v: int) -> int:
        if v < 1:
            raise ValueError("n_iter must be >= 1")
        return v


class AlgoConfig(StrictModel):
    fixed: dict[str, Any]
    space: dict[str, list[Any]]

    @field_validator("space")
    @classmethod
    def _non_empty(cls, v: dict[str, list[Any]]) -> dict[str, list[Any]]:
        for name, values in v.items():
            if not values:
                raise ValueError(f"search space {name!r} is empty")
        return v


class ModelsConfig(StrictModel):
    early_n: int
    seeds: Seeds
    search: SearchConfig
    algos: dict[Algo, AlgoConfig]

    @field_validator("early_n")
    @classmethod
    def _early_positive(cls, v: int) -> int:
        if v < 1:
            raise ValueError("early_n must be >= 1")
        return v


def load_models_config(path: str | Path = "models") -> ModelsConfig:
    return ModelsConfig.model_validate(load_yaml(path))
