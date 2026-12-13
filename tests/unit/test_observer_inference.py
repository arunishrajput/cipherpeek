"""Tasks 5.1–5.2: live inference in the observer pipeline (early + final, top-3 + unknown,
latency) and model hot-swap, driven by a fake source and a tiny trained registry."""

import json
from pathlib import Path

import numpy as np
import pytest
from inference_fakes import RF, XGB, FakeSource, Registry, build_registry, obs_cfg

from cipherpeek.common import index
from cipherpeek.common.schema import PacketEvent
from cipherpeek.common.tracestore import read_trace
from cipherpeek.features import tabular
from cipherpeek.models import metrics, registry
from cipherpeek.observer.config import ObserverConfig
from cipherpeek.observer.inference import ModelBank, ModelKey, UnknownModel
from cipherpeek.observer.service import InferenceOff, ObserverService


@pytest.fixture(scope="module")
def setup(tmp_path_factory: pytest.TempPathFactory) -> tuple[ObserverConfig, Registry]:
    tmp = tmp_path_factory.mktemp("inf")
    cfg = obs_cfg(tmp)
    return cfg, build_registry(tmp, cfg)


def traces(reg: Registry, kind: str = "monitored", n: int = 3) -> list[np.ndarray]:
    recs = [r for r in reg.records if r.kind == kind][:n]
    return [read_trace(index.trace_file(reg.data, r)) for r in recs]


def events_of(trace: np.ndarray, t0: float) -> list[PacketEvent]:
    return [
        PacketEvent(t0 + float(t), int(d), int(n))
        for t, d, n in zip(trace["t"], trace["direction"], trace["length"], strict=True)
    ]


def drain(q) -> list[dict]:
    return [json.loads(q.get_nowait()) for _ in range(q.qsize())]


def offline(reg: Registry, key: ModelKey, stage: str, trace: np.ndarray) -> dict:
    """The training-side computation, written out independently of the observer code."""
    e = reg.live.entry(key.mode_tag, key.attacker, key.algo)
    model, meta = registry.load(getattr(e, stage), reg.segmenter_version, root=reg.root)
    n = meta["truncate_n"]
    x = tabular.extract(tabular.truncate(trace, n) if n else trace)
    proba = model.predict_proba(x[None, :])
    unmon = meta["classes"].index("unmonitored")
    _, score = metrics.ow_decision(proba, unmon)
    order = [i for i in np.argsort(-proba[0], kind="stable") if i != unmon][:3]
    return {
        "labels": [meta["classes"][i] for i in order],
        "unknown": not score[0] >= meta["open_world"]["threshold"],
    }


# --- the model bank ------------------------------------------------------------------------------


def test_bank_preloads_every_live_entry(setup) -> None:
    _, reg = setup
    bank = reg.bank()
    assert set(bank.pairs) == {RF, XGB} and not bank.errors
    assert bank.active_key == RF
    for pair in bank.pairs.values():
        assert pair.final.truncate_n is None and pair.early_n == 50  # from the early meta
        assert pair.final.classes[pair.final.unmonitored] == "unmonitored"
        meta = registry.read_meta(pair.final.model_id, reg.root)
        assert pair.final.threshold == meta["open_world"]["threshold"]
    d = bank.describe()
    assert d["active"] == RF.as_dict() and [m["loaded"] for m in d["models"]] == [True, True]


def test_bank_reports_unloadable_models_and_never_uses_them(setup) -> None:
    _, reg = setup
    wrong = ModelBank.load(reg.live, "9-otherseg", RF, reg.root)  # segmenter version mismatch
    assert not wrong.pairs and wrong.active is None
    assert all("segmenter" in why for why in wrong.errors.values())
    missing = registry.LiveConfig(
        models=(
            registry.LiveEntry(mode_tag="m9", attacker="aware", algo="rf", final="x", early="y"),
        )
    )
    bank = ModelBank.load(missing, reg.segmenter_version, RF, reg.root)
    row = bank.describe()["models"][0]
    assert row["loaded"] is False and "not in the registry" in row["error"]
    with pytest.raises(UnknownModel):
        bank.select(ModelKey("m9", "aware", "rf"))


def test_loaded_model_prediction_equals_the_training_side_rule(setup) -> None:
    _, reg = setup
    bank = reg.bank()
    for key in (RF, XGB):
        pair = bank.pairs[key]
        for tr in traces(reg, "monitored") + traces(reg, "unmonitored"):
            for stage, lm in (("final", pair.final), ("early", pair.early)):
                got = lm.predict(tr)
                want = offline(reg, key, stage, tr)
                assert [x["label"] for x in got["top3"]] == want["labels"]
                assert got["unknown"] == want["unknown"]
                assert "unmonitored" not in want["labels"] and len(got["top3"]) == 3
                ps = [x["p"] for x in got["top3"]]
                assert ps == sorted(ps, reverse=True)


# --- the pipeline ---------------------------------------------------------------------------------


async def test_early_then_final_prediction_with_latency(setup) -> None:
    cfg, reg = setup
    svc = ObserverService(cfg, FakeSource(), bank=reg.bank())
    q = svc.broadcaster.subscribe()
    tr = traces(reg)[0]
    evs = events_of(tr, 1000.0)
    for e in evs:
        svc.on_event(e)
    close_at = evs[-1].t + cfg.segmenter.idle_gap_s + 0.3
    svc.tick(close_at)
    msgs = drain(q)
    kinds = [m["type"] for m in msgs]
    assert kinds == [
        "segment_start",
        "packets",
        "prediction",
        "packets",
        "segment_end",
        "prediction",
    ]
    early, final = msgs[2], msgs[5]
    assert len(msgs[1]["events"]) == 50  # the early prediction follows the 50th packet
    assert early["stage"] == "early" and early["n_packets"] == 50
    assert final["stage"] == "final" and final["n_packets"] == len(tr)
    pair = svc.bank.pairs[RF]
    assert early["model_id"] == pair.early.model_id and final["model_id"] == pair.final.model_id
    for m, stage in ((early, "early"), (final, "final")):
        assert m["source"] == "live" and m["seg_id"] == 0
        assert m["mode_tag"] == "m0" and m["attacker"] == "baseline" and m["algo"] == "rf"
        assert m["latency_ms"] >= 0 and m["threshold"] > 0
        want = offline(reg, RF, stage, tr)
        assert [x["label"] for x in m["top3"]] == want["labels"]
        assert m["unknown"] == want["unknown"]
    assert final["cutoff_lag_ms"] == pytest.approx(300.0, abs=1e-3)
    assert "cutoff_lag_ms" not in early
    assert svc.predictions == {"early": 1, "final": 1, "errors": 0}


async def test_hot_swap_takes_effect_from_the_next_segment(setup) -> None:
    cfg, reg = setup
    svc = ObserverService(cfg, FakeSource(), bank=reg.bank())
    q = svc.broadcaster.subscribe()
    a, b = traces(reg, n=2)
    first = events_of(a, 1000.0)
    for e in first[:10]:
        svc.on_event(e)
    info = svc.set_model("m0", "baseline", "xgb")  # mid-segment
    assert info["algo"] == "xgb"
    for e in first[10:]:
        svc.on_event(e)
    second = events_of(b, first[-1].t + 5.0)
    for e in second:
        svc.on_event(e)
    svc.tick(second[-1].t + 5.0)
    preds = [m for m in drain(q) if m["type"] in ("prediction", "model")]
    rf, xgb = svc.bank.pairs[RF], svc.bank.pairs[XGB]
    assert [(m["type"], m.get("seg_id"), m.get("model_id")) for m in preds] == [
        ("model", None, None),
        ("prediction", 0, rf.early.model_id),
        ("prediction", 0, rf.final.model_id),
        ("prediction", 1, xgb.early.model_id),
        ("prediction", 1, xgb.final.model_id),
    ]
    assert svc.bank.swaps == 1


async def test_algo_defaults_to_the_current_one_and_unknown_pairs_are_refused(setup) -> None:
    cfg, reg = setup
    svc = ObserverService(cfg, FakeSource(), bank=reg.bank(XGB))
    assert svc.set_model("m0", "baseline")["algo"] == "xgb"
    with pytest.raises(UnknownModel):
        svc.set_model("m1-abc", "aware")
    with pytest.raises(InferenceOff):
        ObserverService(cfg, FakeSource()).set_model("m0", "baseline")


async def test_discarded_segments_get_no_prediction(setup) -> None:
    cfg, reg = setup
    svc = ObserverService(cfg, FakeSource(), bank=reg.bank())
    q = svc.broadcaster.subscribe()
    for e in events_of(traces(reg)[0][:30], 1000.0):  # < min_packets: noise
        svc.on_event(e)
    svc.tick(1010.0)
    assert not [m for m in drain(q) if m["type"] == "prediction"]


def test_a_bank_checked_against_another_segmenter_is_refused(setup) -> None:
    cfg, reg = setup
    other = cfg.model_copy(update={"segmenter": cfg.segmenter.model_copy(update={"idle_gap_s": 2})})
    with pytest.raises(ValueError, match="segmenter"):
        ObserverService(other, FakeSource(), bank=reg.bank())


async def test_a_failing_model_never_stops_the_pipeline(setup, tmp_path: Path) -> None:
    cfg, reg = setup
    bank = reg.bank()
    pair = bank.pairs[RF]

    class Broken:
        def predict_proba(self, x):
            raise RuntimeError("boom")

    object.__setattr__(pair.early, "model", Broken())
    svc = ObserverService(cfg, FakeSource(), bank=bank)
    q = svc.broadcaster.subscribe()
    evs = events_of(traces(reg)[0], 1000.0)
    for e in evs:
        svc.on_event(e)
    svc.tick(evs[-1].t + 5)
    msgs = drain(q)
    assert [m["stage"] for m in msgs if m["type"] == "prediction"] == ["final"]
    assert svc.predictions["errors"] == 1
    assert msgs[-2]["type"] == "segment_end"
