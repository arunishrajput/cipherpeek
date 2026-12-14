"""Schema of `configs/experiments.yaml`."""

from pathlib import Path
from typing import Any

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


class SimValidityConfig(StrictModel):
    """Task 8.8: simulated Mode 1 on m0 traces vs live Mode 1 (EXPERIMENTS §4)."""

    m0: SelectorConfig
    m1: SelectorConfig  # the live Mode 1 dataset whose parameters the simulator reproduces
    algos: tuple[Algo, ...]
    busy_ms: float  # cover is skipped this soon after a real packet of the same direction
    seed: int


class Exp3SimAblations(StrictModel):
    reference: dict[str, float]  # K, P, delay_ms, quantile of the point the variants change
    variants: dict[str, dict[str, Any]]  # name -> Mode 2 design overrides


class Exp3SimConfig(StrictModel):
    """Task 8.9: the SIMULATED sweep K x P x delay budget (EXPERIMENTS Exp 3, ADR-007)."""

    selector: SelectorConfig
    algos: tuple[Algo, ...]
    K: tuple[int, ...]
    P: tuple[int, ...]
    delay_ms: tuple[int, ...]
    quantile: tuple[float, ...]
    ablations: Exp3SimAblations
    demo_max_delay_ms: int  # operating-point rule (c): fixed before the sweep ran


class Exp3Overhead(StrictModel):
    env: str
    modes: tuple[str, ...]  # dataset mode tags interleaved by `collect overhead` (m0 first)


class Exp3Config(StrictModel):
    """Exp 3 LIVE (task 9.6): each operating point's live Mode 2 dataset vs the m0 reference."""

    baseline: SelectorConfig  # m0 monitored: the BO reference
    points_file: str  # configs/ name of the operating points (K, P, D, sets, primary)
    points: dict[str, SelectorConfig]  # point name -> its live dataset (m2-<live config id>)
    algos: tuple[Algo, ...]
    sim: str  # the SIMULATED sweep the live points are compared with (by point name)
    overhead: Exp3Overhead


class ExperimentsConfig(StrictModel):
    exp1: Exp1Config
    exp2: Exp2Config
    size_hist: SizeHistConfig
    exp4: Exp4Config
    latency: LatencyConfig
    parity: ParityConfig
    live_e2e: LiveE2EConfig
    baselines: BaselinesConfig
    sim_validity: SimValidityConfig
    exp3_sim: Exp3SimConfig
    exp3: Exp3Config


def load_experiments_config(path: str | Path = "experiments") -> ExperimentsConfig:
    return ExperimentsConfig.model_validate(load_yaml(path))
