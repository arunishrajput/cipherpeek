"""Model registry and the live mapping (task 4.6, ARCHITECTURE §13).

`artifacts/models/<model_id>/model.joblib` + `meta.json`. The meta records what the model is
(algo, stage, attacker kind, train mode tag), what it was trained on (selector, data hash), the
versions it depends on (FEATURE_VERSION, segmenter version), its classes and its open-world
threshold. `load` refuses a model whose feature or segmenter version differs from the caller's.

`configs/live.yaml` maps (mode_tag, attacker, algo) to a final + early model id. `cipherpeek
train` writes it; the live observer (P5) reads it, and the threshold comes from each model's meta.
"""

import hashlib
import json
import os
import shutil
import uuid
from pathlib import Path
from typing import Any, Literal

import joblib
import yaml

from cipherpeek.common.config import StrictModel, load_yaml
from cipherpeek.common.paths import artifacts_dir, configs_dir
from cipherpeek.common.provenance import write_json
from cipherpeek.features import tabular
from cipherpeek.models.config import Algo

MODEL_FILE = "model.joblib"
META_FILE = "meta.json"
Attacker = Literal["baseline", "aware"]
Stage = Literal["final", "early"]


class RegistryError(RuntimeError):
    pass


def registry_dir() -> Path:
    return artifacts_dir() / "models"


def attacker_kind(mode_tag: str) -> Attacker:
    """`baseline` = trained on m0; `aware` = trained on the defended mode it is used against."""
    return "baseline" if mode_tag == "m0" else "aware"


def make_model_id(mode_tag: str, attacker: str, algo: str, stage: str, inputs: dict) -> str:
    """Readable prefix + 8 hex of the training inputs: same inputs, same id."""
    digest = hashlib.sha256(json.dumps(inputs, sort_keys=True, default=str).encode()).hexdigest()
    return f"{mode_tag}-{attacker}-{algo}-{stage}-{digest[:8]}"


def save(model: Any, meta: dict[str, Any], root: Path | None = None) -> Path:
    """Write model + meta atomically; an existing entry with the same id is replaced."""
    root = root or registry_dir()
    model_id = meta["model_id"]
    final = root / model_id
    tmp = root / f".tmp-{model_id}-{uuid.uuid4().hex[:8]}"
    tmp.mkdir(parents=True)
    try:
        joblib.dump(model, tmp / MODEL_FILE)
        write_json(tmp / META_FILE, meta)
        if final.exists():
            shutil.rmtree(final)
        os.replace(tmp, final)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return final


def read_meta(model_id: str, root: Path | None = None) -> dict[str, Any]:
    path = (root or registry_dir()) / model_id / META_FILE
    if not path.exists():
        raise RegistryError(f"model {model_id!r} is not in the registry ({path.parent})")
    return json.loads(path.read_text(encoding="utf-8"))


def list_models(root: Path | None = None) -> list[dict[str, Any]]:
    root = root or registry_dir()
    if not root.exists():
        return []
    return [read_meta(p.name, root) for p in sorted(root.iterdir()) if (p / META_FILE).exists()]


def load(
    model_id: str,
    segmenter_version: str,
    feature_version: str = tabular.FEATURE_VERSION,
    root: Path | None = None,
) -> tuple[Any, dict[str, Any]]:
    """Load a model, refusing it unless its versions match the running extractor + segmenter."""
    meta = read_meta(model_id, root)
    have = meta["versions"]
    if have["feature"] != feature_version:
        raise RegistryError(
            f"{model_id}: trained with FEATURE_VERSION {have['feature']}, running {feature_version}"
        )
    if have["segmenter"] != segmenter_version:
        raise RegistryError(
            f"{model_id}: trained on segmenter {have['segmenter']}, running {segmenter_version}"
        )
    model = joblib.load((root or registry_dir()) / model_id / MODEL_FILE)
    n = len(getattr(model, "classes_", []))
    if n != len(meta["classes"]):
        raise RegistryError(f"{model_id}: model has {n} classes, meta lists {len(meta['classes'])}")
    return model, meta


# --- configs/live.yaml ---------------------------------------------------------------------------

LIVE_HEADER = """\
# Live model mapping (ARCHITECTURE §13), written by `cipherpeek train`; P5's observer reads it.
# Each entry maps (mode_tag, attacker, algo) to a registered final model and early-prefix model
# (artifacts/models/<id>/). The open-world threshold and the early model's n come from each
# model's meta.json (threshold_source: model_meta), so they can't drift from what was trained.
# Models load only if their FEATURE_VERSION and segmenter version match the running code.
"""


class LiveEntry(StrictModel):
    mode_tag: str
    attacker: Attacker
    algo: Algo
    final: str
    early: str


class LiveConfig(StrictModel):
    threshold_source: Literal["model_meta"] = "model_meta"
    models: tuple[LiveEntry, ...] = ()

    def entry(self, mode_tag: str, attacker: str, algo: str) -> LiveEntry:
        for e in self.models:
            if (e.mode_tag, e.attacker, e.algo) == (mode_tag, attacker, algo):
                return e
        raise RegistryError(f"configs/live.yaml has no entry for {mode_tag}/{attacker}/{algo}")


def live_path() -> Path:
    return configs_dir() / "live.yaml"


def load_live_config(path: Path | None = None) -> LiveConfig:
    path = path or live_path()
    return LiveConfig.model_validate(load_yaml(path)) if path.exists() else LiveConfig()


def update_live_config(entries: list[LiveEntry], path: Path | None = None) -> LiveConfig:
    """Replace the entries with the same (mode_tag, attacker, algo); keep the others."""
    path = path or live_path()
    keys = {(e.mode_tag, e.attacker, e.algo) for e in entries}
    kept = [
        e for e in load_live_config(path).models if (e.mode_tag, e.attacker, e.algo) not in keys
    ]
    cfg = LiveConfig(
        models=tuple(sorted([*kept, *entries], key=lambda e: (e.mode_tag, e.attacker, e.algo)))
    )
    body = yaml.safe_dump(cfg.model_dump(mode="json"), sort_keys=False)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(LIVE_HEADER + body, encoding="utf-8")
    os.replace(tmp, path)
    return cfg


def check_live(
    cfg: LiveConfig, segmenter_version: str, root: Path | None = None
) -> list[dict[str, Any]]:
    """Load every model in the mapping (with version checks); one summary row per model."""
    rows = []
    for e in cfg.models:
        for stage in ("final", "early"):
            model_id = getattr(e, stage)
            _, meta = load(model_id, segmenter_version, root=root)
            if meta["stage"] != stage or meta["algo"] != e.algo:
                raise RegistryError(f"{model_id}: meta says {meta['algo']}/{meta['stage']}")
            if stage == "early" and not meta.get("truncate_n"):
                raise RegistryError(f"{model_id}: an early model needs truncate_n in its meta")
            rows.append(
                {
                    "mode_tag": e.mode_tag,
                    "attacker": e.attacker,
                    "algo": e.algo,
                    "stage": stage,
                    "model_id": model_id,
                    "truncate_n": meta.get("truncate_n"),
                    "threshold": meta["open_world"]["threshold"],
                    "n_classes": len(meta["classes"]),
                }
            )
    return rows
