"""Schema of `configs/calibration.yaml` (sizes and rules; the outcome is measured)."""

from pathlib import Path

from pydantic import Field, NonNegativeInt, PositiveInt

from cipherpeek.common.config import StrictModel, load_yaml
from cipherpeek.features import tabular
from cipherpeek.models.config import Algo


class Collect(StrictModel):
    modes: tuple[str, ...]
    rounds: PositiveInt
    visits: PositiveInt
    unmonitored_visits: NonNegativeInt


class Fit(StrictModel):
    algo: Algo
    no_timing_groups: tuple[str, ...]
    min_gain: float = Field(ge=0, le=1)

    def kept_groups(self) -> tuple[str, ...]:
        """The feature groups of the timing-free variant (every group not dropped)."""
        drop = set(tabular.check_groups(self.no_timing_groups))
        return tuple(g for g in tabular.GROUPS if g not in drop)


class CalibrationConfig(StrictModel):
    home_env: str
    collect: Collect
    fit: Fit


def load_calibration_config(path: Path | None = None) -> CalibrationConfig:
    return CalibrationConfig.model_validate(load_yaml(path or "calibration"))
