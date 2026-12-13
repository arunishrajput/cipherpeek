"""Schema of `configs/experiments.yaml`."""

from pathlib import Path

from pydantic import field_validator

from cipherpeek.common.config import StrictModel, load_yaml
from cipherpeek.features import tabular
from cipherpeek.models.config import Algo
from cipherpeek.models.dataset import Selector


class SelectorConfig(StrictModel):
    env: str
    mode_tag: str
    kinds: tuple[str, ...]

    def selector(self) -> Selector:
        return Selector(env=self.env, mode_tag=self.mode_tag, kinds=self.kinds)


class Variant(StrictModel):
    groups_off: tuple[str, ...] = ()
    early: bool = False

    @field_validator("groups_off")
    @classmethod
    def _known(cls, v: tuple[str, ...]) -> tuple[str, ...]:
        tabular.check_groups(v)
        return v

    def groups(self) -> tuple[str, ...]:
        return tuple(g for g in tabular.GROUPS if g not in self.groups_off)


class Exp1Config(StrictModel):
    selector: SelectorConfig
    algos: tuple[Algo, ...]
    variants: dict[str, Variant]
    importance_top_k: int


class Exp4Config(StrictModel):
    selector: SelectorConfig
    algos: tuple[Algo, ...]
    variants: dict[str, Variant]
    tpr_target: float


class LatencyConfig(StrictModel):
    selector: SelectorConfig
    warmup: int


class ExperimentsConfig(StrictModel):
    exp1: Exp1Config
    exp4: Exp4Config
    latency: LatencyConfig


def load_experiments_config(path: str | Path = "experiments") -> ExperimentsConfig:
    return ExperimentsConfig.model_validate(load_yaml(path))
