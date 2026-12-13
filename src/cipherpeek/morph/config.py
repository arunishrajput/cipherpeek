"""Schema of `configs/mode2.yaml` (ADR-007) and the per-point knobs."""

from pathlib import Path
from typing import Any, Literal

from pydantic import PositiveInt, model_validator

from cipherpeek.common.config import StrictModel, load_yaml


class PrefixParams(StrictModel):
    symbols: PositiveInt
    base_bytes: PositiveInt
    max_bucket: PositiveInt
    min_support: PositiveInt


class TailRates(StrictModel):
    up: PositiveInt
    down: PositiveInt


class TailParams(StrictModel):
    rate_hz: TailRates
    quantum: PositiveInt


class SetsParams(StrictModel):
    delay_ms: PositiveInt
    quantile: float


class Mode2Design(StrictModel):
    """Everything about Mode 2 except the per-point knobs."""

    cell_wire: PositiveInt
    slot_ms: PositiveInt
    quantile: float
    decide_ms: PositiveInt
    burst_gap_us: PositiveInt
    prefix: PrefixParams
    tail: TailParams
    routing: Literal["destination", "trie"]
    seed: int
    sets: SetsParams

    @model_validator(mode="after")
    def _check(self) -> "Mode2Design":
        if not (0 < self.quantile <= 1 and 0 < self.sets.quantile <= 1):
            raise ValueError("quantiles must be in (0, 1]")
        for name in ("decide_ms",):
            if getattr(self, name) % self.slot_ms:
                raise ValueError(f"{name} must be a multiple of slot_ms")
        if self.sets.delay_ms % self.slot_ms:
            raise ValueError("sets.delay_ms must be a multiple of slot_ms")
        if self.burst_gap_us * 1000 >= self.slot_ms * 1_000_000:
            raise ValueError("burst_gap_us must be far below slot_ms")
        return self


class Mode2Params(Mode2Design):
    """One Mode 2 configuration: the design plus K (set size), P (templates per set) and the delay
    budget. `delay_ms` must be a positive multiple of `slot_ms` (a byte waits at most delay_ms)."""

    K: PositiveInt
    P: PositiveInt
    delay_ms: PositiveInt

    @model_validator(mode="after")
    def _delay(self) -> "Mode2Params":
        if self.delay_ms % self.slot_ms:
            raise ValueError("delay_ms must be a positive multiple of slot_ms")
        return self

    @property
    def slot_s(self) -> float:
        return self.slot_ms / 1000

    @property
    def d(self) -> int:
        """The delay budget in slots."""
        return self.delay_ms // self.slot_ms

    @property
    def k_decide(self) -> int:
        """The slot at whose start the template takes over."""
        return self.decide_ms // self.slot_ms

    def tail_per_slot(self, direction_index: int) -> int:
        rate = self.tail.rate_hz.up if direction_index == 0 else self.tail.rate_hz.down
        return max(1, round(rate * self.slot_s))


def load_mode2_design(path: str | Path = "mode2") -> Mode2Design:
    return Mode2Design.model_validate(load_yaml(path))


def make_params(design: Mode2Design, **knobs: Any) -> Mode2Params:
    """The design with K, P, delay_ms (and any design overrides, e.g. an ablation's quantile)."""
    doc = design.model_dump()
    for key, value in knobs.items():
        if isinstance(value, dict) and isinstance(doc.get(key), dict):
            doc[key] = {**doc[key], **value}
        else:
            doc[key] = value
    return Mode2Params.model_validate(doc)
