"""Live inference (ARCHITECTURE §10, tasks 5.1–5.2): the preloaded models and one prediction.

Every model in `configs/live.yaml` is loaded at start-up through the registry, which refuses a
model trained with another FEATURE_VERSION or segmenter version, so a stale model is reported,
never silently used. One (mode_tag, attacker, algo) pair is active; `select` swaps it at run time,
and the service binds the active pair to each segment when it starts, so a swap takes effect from
the next segment.

A prediction takes exactly the training path: the segment's events → `to_trace` → (for the early
model, `truncate` to its n) → `tabular.extract` → `predict_proba` → the open-world unknown rule
(`models.metrics.ow_decision`, the function Exp 4 evaluates). τ and n come from the model's meta.
The top-3 lists monitored sites only; "unknown" means the argmax is `unmonitored` or the best
monitored probability is below τ (EXPERIMENTS §3.2).
"""

import logging
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from cipherpeek.features import tabular
from cipherpeek.models import metrics, registry
from cipherpeek.observer.config import ObserverConfig
from cipherpeek.observer.segmenter import segmenter_version

log = logging.getLogger(__name__)

TOP_K = 3  # FR-L2: top-3 + confidence
P_DECIMALS = 4  # probabilities on the WebSocket


@dataclass(frozen=True, slots=True)
class ModelKey:
    mode_tag: str
    attacker: str
    algo: str

    def as_dict(self) -> dict[str, str]:
        return {"mode_tag": self.mode_tag, "attacker": self.attacker, "algo": self.algo}


@dataclass(frozen=True)
class LoadedModel:
    model_id: str
    stage: str  # final | early
    model: Any
    classes: tuple[str, ...]
    unmonitored: int  # column of the `unmonitored` class
    threshold: float  # τ, from the meta
    truncate_n: int | None  # the early model's n, from the meta (None for final)

    @classmethod
    def from_registry(
        cls, model_id: str, stage: str, segmenter_version: str, root: Path | None = None
    ) -> "LoadedModel":
        model, meta = registry.load(model_id, segmenter_version, root=root)
        if meta["stage"] != stage:
            raise registry.RegistryError(f"{model_id}: meta says stage {meta['stage']!r}")
        n = meta.get("truncate_n")
        if stage == "early" and not n:
            raise registry.RegistryError(f"{model_id}: an early model needs truncate_n")
        classes = tuple(meta["classes"])
        return cls(
            model_id=model_id,
            stage=stage,
            model=model,
            classes=classes,
            unmonitored=classes.index(meta["unmonitored_class"]),
            threshold=float(meta["open_world"]["threshold"]),
            truncate_n=int(n) if n else None,
        )

    def predict(self, trace: np.ndarray) -> dict[str, Any]:
        """Top-3 monitored sites + the unknown verdict for one trace (TRACE_DTYPE)."""
        x = tabular.extract(tabular.truncate(trace, self.truncate_n) if self.truncate_n else trace)
        proba = self.model.predict_proba(x[None, :])
        _, score = metrics.ow_decision(proba, self.unmonitored)
        p = proba[0]
        order = [int(i) for i in np.argsort(-p, kind="stable") if i != self.unmonitored]
        return {
            "top3": [
                {"label": self.classes[i], "p": round(float(p[i]), P_DECIMALS)}
                for i in order[:TOP_K]
            ],
            "unknown": not bool(score[0] >= self.threshold),  # score is -inf: argmax unmonitored
            "p_unmonitored": round(float(p[self.unmonitored]), P_DECIMALS),
            "threshold": round(self.threshold, P_DECIMALS),
        }

    def describe(self) -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "threshold": self.threshold,
            "truncate_n": self.truncate_n,
            "n_classes": len(self.classes),
        }


@dataclass(frozen=True)
class ModelPair:
    key: ModelKey
    final: LoadedModel
    early: LoadedModel

    @property
    def early_n(self) -> int:
        assert self.early.truncate_n is not None
        return self.early.truncate_n


class UnknownModel(KeyError):
    pass


class ModelBank:
    """Every configured model, preloaded, and the active pair."""

    def __init__(
        self,
        pairs: dict[ModelKey, ModelPair],
        errors: dict[ModelKey, str] | None = None,
        active: ModelKey | None = None,
        order: Iterable[ModelKey] | None = None,
        segmenter_version: str | None = None,
    ) -> None:
        self.segmenter_version = segmenter_version  # the version every model was checked against
        self.pairs = pairs
        self.errors = errors or {}
        self.order = list(order) if order is not None else [*pairs, *self.errors]
        self.active_key = active if active in pairs else None
        self.swaps = 0

    @classmethod
    def load(
        cls,
        live: registry.LiveConfig,
        segmenter_version: str,
        default: ModelKey,
        root: Path | None = None,
    ) -> "ModelBank":
        """Load every entry; a model that fails to load is reported in `errors`, not fatal (the
        observer must keep capturing and recording without models, e.g. on a fresh clone)."""
        pairs: dict[ModelKey, ModelPair] = {}
        errors: dict[ModelKey, str] = {}
        order: list[ModelKey] = []
        for e in live.models:
            key = ModelKey(e.mode_tag, e.attacker, e.algo)
            order.append(key)
            try:
                pairs[key] = ModelPair(
                    key,
                    LoadedModel.from_registry(e.final, "final", segmenter_version, root),
                    LoadedModel.from_registry(e.early, "early", segmenter_version, root),
                )
            except (registry.RegistryError, OSError, ValueError) as exc:
                errors[key] = f"{type(exc).__name__}: {exc}"
                log.warning("model %s/%s/%s not loaded: %s", *key.as_dict().values(), exc)
        if default not in pairs:
            log.warning("default model %s/%s/%s is not loaded", *default.as_dict().values())
        return cls(pairs, errors, default, order, segmenter_version)

    @property
    def active(self) -> ModelPair | None:
        return self.pairs.get(self.active_key) if self.active_key else None

    def select(self, key: ModelKey) -> ModelPair:
        if key not in self.pairs:
            why = self.errors.get(key, "not in configs/live.yaml")
            raise UnknownModel(f"{key.mode_tag}/{key.attacker}/{key.algo}: {why}")
        if key != self.active_key:
            self.swaps += 1
        self.active_key = key
        return self.pairs[key]

    def describe(self) -> dict[str, Any]:
        rows = []
        for key in self.order:
            pair = self.pairs.get(key)
            rows.append(
                {
                    **key.as_dict(),
                    "loaded": pair is not None,
                    "active": key == self.active_key,
                    "final": pair.final.describe() if pair else None,
                    "early": pair.early.describe() if pair else None,
                    "error": self.errors.get(key),
                }
            )
        return {
            "active": self.active_key.as_dict() if self.active_key else None,
            "swaps": self.swaps,
            "models": rows,
        }


def load_bank(cfg: ObserverConfig, live_path: Path | None = None) -> ModelBank:
    """The observer's models: configs/live.yaml, checked against the running segmenter."""
    d = cfg.inference.default_model
    return ModelBank.load(
        registry.load_live_config(live_path),
        segmenter_version(cfg.segmenter),
        ModelKey(d.mode_tag, d.attacker, d.algo),
    )
