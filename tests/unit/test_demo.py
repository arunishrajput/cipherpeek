"""Task 5.5 (demo launcher helpers) and the operator-side playlist builder (task 5.3)."""

import json
from pathlib import Path

import pytest
from model_fakes import record

from cipherpeek.collector import demo
from cipherpeek.collector.apis import InfraError
from cipherpeek.collector.config import load_sites
from cipherpeek.observer.replay import load_playlist


def test_resolve_target_by_id_or_url() -> None:
    sites = load_sites()
    site = sites.by_kind("monitored")[0]
    assert demo.resolve_target(sites, site.id) == (site.id, site.url)
    assert demo.resolve_target(sites, site.url) == (site.id, site.url)
    assert demo.resolve_target(sites, "https://example.org/") == (None, "https://example.org/")
    with pytest.raises(KeyError):
        demo.resolve_target(sites, "no-such-site")
    with pytest.raises(ValueError):
        demo.resolve_target(sites, "http://plain.example/")


class FakeApis:
    """/status answers: the segmenter's kept count rises after `after` polls."""

    def __init__(self, after: int, source: str = "live") -> None:
        self.after, self.source, self.polls = after, source, 0

    def observer_status(self) -> dict:
        self.polls += 1
        kept = 5 + (self.polls > self.after)
        return {"source": self.source, "segmenter": {"kept": kept, "state": "idle"}}


def test_dwell_ends_once_the_observer_cut_the_load(monkeypatch) -> None:
    import time

    apis = FakeApis(after=3)
    t = time.time()
    assert demo.dwell_until_cut(apis, 5, t, t, 0.0, 30.0, 0.0) is True  # type: ignore[arg-type]
    assert apis.polls == 4
    never = FakeApis(after=10**9)
    assert demo.dwell_until_cut(never, 5, t - 31, t - 30, 0.0, 30.0, 0.0) is False  # type: ignore[arg-type]


def test_demo_refuses_to_run_while_the_observer_replays() -> None:
    with pytest.raises(InfraError):
        demo.observer_segmenter(FakeApis(0, source="replay"))  # type: ignore[arg-type]


def recs() -> list:
    out = []
    for site in ("kilo", "lima", "mike"):
        for i in range(3):
            out.append(record(site_id=site, round_id=f"r0{i + 1}", env="home-wifi"))
    out.append(record(site_id="kilo", status="quarantined", env="home-wifi"))
    out.append(record(site_id="oscar", kind="unmonitored", env="home-wifi"))
    return out


def test_playlists_are_label_free_and_reproducible(tmp_path: Path) -> None:
    rs = recs()
    picks = demo.pick_traces(rs, "home-wifi", "m0", ["monitored"], ["mike", "kilo"], None, 2, 0)
    assert [p.site_id for p in picks] == ["mike", "mike", "kilo", "kilo"]  # the order given
    ok_ids = {r.trace_id for r in rs if r.status == "ok"}
    assert all(Path(p.rel_path).stem in ok_ids for p in picks)
    assert picks == demo.pick_traces(
        rs, "home-wifi", "m0", ["monitored"], ["mike", "kilo"], None, 2, 0
    )
    one = demo.pick_traces(rs, "home-wifi", "m0", ["monitored"], None, ["r02"], 1, 3)
    assert sorted(p.site_id for p in one) == ["kilo", "lima", "mike"]
    assert all("/r02/" in p.rel_path for p in one)
    with pytest.raises(ValueError):
        demo.pick_traces(rs, "home-wifi", "m0", ["monitored"], ["zulu"], None, 1, 0)
    path = tmp_path / "act1.json"
    demo.make_playlist(path, picks)
    text = path.read_text()
    assert not any(p.site_id in text for p in picks)  # no labels in the file
    assert set(json.loads(text)) == {"playlist_version", "items"}
    assert list(load_playlist(path).items) == [p.rel_path for p in picks]
