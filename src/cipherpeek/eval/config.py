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


class Exp2Config(StrictModel):
    baseline: SelectorConfig  # what the baseline attacker trained on (m0)
    defended: SelectorConfig  # the defended traffic (m1-<cfg>)
    algos: tuple[Algo, ...]


class SizeHistConfig(StrictModel):
    baseline: SelectorConfig
    defended: SelectorConfig


class Exp4Config(StrictModel):
    selector: SelectorConfig
    algos: tuple[Algo, ...]
    variants: dict[str, Variant]
    tpr_target: float


class LatencyConfig(StrictModel):
    selector: SelectorConfig
    warmup: int


class ModelRef(StrictModel):
    mode_tag: str
    attacker: str


class ParitySelector(StrictModel):
    env: str
    mode_tag: str


class ParityConfig(StrictModel):
    selector: ParitySelector
    model: ModelRef
    algos: tuple[Algo, ...]
    primary_algo: Algo
    flag_drop: float

    @field_validator("flag_drop")
    @classmethod
    def _fraction(cls, v: float) -> float:
        if not 0 < v < 1:
            raise ValueError("flag_drop is a fraction in (0, 1)")
        return v


class LiveModelRef(ModelRef):
    algo: Algo


class LiveE2EConfig(StrictModel):
    model: LiveModelRef
    visits: int
    latency_target_ms: float
    wait_final_s: float


class BaselinesConfig(StrictModel):
    page_load: SelectorConfig


class ExperimentsConfig(StrictModel):
    exp1: Exp1Config
    exp2: Exp2Config
    size_hist: SizeHistConfig
    exp4: Exp4Config
    latency: LatencyConfig
    parity: ParityConfig
    live_e2e: LiveE2EConfig
    baselines: BaselinesConfig


def load_experiments_config(path: str | Path = "experiments") -> ExperimentsConfig:
    return ExperimentsConfig.model_validate(load_yaml(path))
