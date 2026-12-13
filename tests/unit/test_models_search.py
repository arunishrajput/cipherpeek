"""Random search + nested CV (task 4.5) on a synthetic dataset: honest nesting, coverage,
determinism (also across process counts)."""

from pathlib import Path

import numpy as np
import pytest
from model_fakes import make_dataset, small_models_config

from cipherpeek.models import cv
from cipherpeek.models.algos import sample_configs
from cipherpeek.models.dataset import Selector, load
from cipherpeek.models.search import Problem, nested_cv, search_many


@pytest.fixture(scope="module")
def mon(tmp_path_factory: pytest.TempPathFactory):
    root = tmp_path_factory.mktemp("search")
    make_dataset(root / "data", n_monitored=4, n_unmonitored=5, rounds=5, visits=3)
    sel = Selector("test-env", "m0", ("monitored",))
    return load(sel, data=root / "data", cache=root / "cache")


def test_sample_configs_is_seeded_distinct_and_capped() -> None:
    space = {"a": [1, 2, 3], "b": ["x", "y"]}
    one = sample_configs(space, 4, seed=0)
    assert one == sample_configs(space, 4, seed=0)
    assert len({tuple(c.items()) for c in one}) == 4
    assert len(sample_configs(space, 100, seed=0)) == 6
    assert sample_configs(space, 4, seed=1) != one


def run(d, n_jobs: int):
    cfg = small_models_config(n_jobs=n_jobs)
    labels = d.labels(open_world=False)
    problem = Problem.from_labels(d.X, labels, "closed")
    outer = cv.loro_folds(d.rounds, labels)
    inner = lambda o: cv.loro_folds(d.rounds, labels, subset=o.train)  # noqa: E731
    return problem, outer, nested_cv(problem, outer, inner, "rf", cfg)


def test_nested_cv_is_honest_and_covers_every_trace(mon) -> None:
    problem, outer, res = run(mon, n_jobs=1)
    assert [r.name for r in res] == [o.name for o in outer]
    assert sorted(np.concatenate([r.test for r in res])) == list(range(len(mon)))
    for o, r in zip(outer, res, strict=True):
        assert r.proba.shape == (len(o.test), problem.n_classes)
        assert np.allclose(r.proba.sum(axis=1), 1)
        # the search only ever validated on rows of this fold's training side
        assert set(r.search.rows) == set(o.train) and not set(r.search.rows) & set(o.test)
        assert len(r.search.scores) == 2 and r.search.best_params in r.search.configs
        assert r.importances.shape == (problem.X.shape[1],)
    top1 = np.mean(np.concatenate([r.proba.argmax(1) == problem.y[r.test] for r in res]))
    assert top1 > 0.5  # the synthetic sites are separable: the pipeline learns something


def test_results_do_not_depend_on_process_count(mon) -> None:
    _, _, a = run(mon, n_jobs=1)
    _, _, b = run(mon, n_jobs=2)
    for x, y in zip(a, b, strict=True):
        assert np.array_equal(x.proba, y.proba) and x.search.scores == y.search.scores


def test_open_world_search_scores_by_auprc(tmp_path: Path) -> None:
    make_dataset(tmp_path / "data", n_monitored=3, n_unmonitored=5, rounds=5, visits=2)
    d = load(Selector("test-env", "m0", ("monitored", "unmonitored")), data=tmp_path / "data")
    labels = d.labels(open_world=True)
    problem = Problem.from_labels(d.X, labels, "open")
    groups = cv.unmonitored_groups(d.site_ids[d.kinds == "unmonitored"], 5, seed=0)
    folds = cv.open_world_folds(d.rounds, d.kinds, d.site_ids, labels, groups)
    res = search_many(problem, {"all": folds}, "xgb", small_models_config())["all"]
    assert all(0.0 <= s <= 1.0 for s in res.scores)
    assert sorted(res.rows) == list(range(len(d)))
    with pytest.raises(ValueError, match="unmonitored class"):
        Problem.from_labels(d.X, d.site_ids, "open")
