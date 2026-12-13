"""THREAT_MODEL §5.6 (P5): replay hands the observer stored trace paths and nothing else.

A playlist's schema has no room for a label or a host, its items can only name OK trace files
under data/traces/ (no quarantine, no traversal, no absolute paths), and the operator-side writer
emits trace paths only even though its caller knows the labels. The observer modules that read
playlists never import the label index (`test_import_boundaries.py` covers every observer module).
Never weaken these tests to make a feature pass (CLAUDE.md rule 1).
"""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from cipherpeek.collector.demo import PlaylistPick, make_playlist
from cipherpeek.observer.replay import Playlist

OK = "traces/home-wifi/m0/r01/0123abcd.parquet"


def test_the_playlist_schema_holds_trace_paths_only() -> None:
    assert set(Playlist.model_fields) == {"playlist_version", "items"}
    for extra in ("labels", "site_id", "sites", "hosts", "url"):
        with pytest.raises(ValidationError):
            Playlist.model_validate({"playlist_version": 1, "items": [OK], extra: ["x"]})


@pytest.mark.parametrize(
    "item",
    [
        "quarantine/home-wifi/m0/r01/0123abcd.parquet",
        "../traces/home-wifi/m0/r01/0123abcd.parquet",
        "/etc/traces/a/b/c.parquet",
        "traces/home-wifi/m0/r01/../../x.parquet",
        "traces/www.example.org/m0/r01/0123abcd.parquet/x",
        "index.jsonl",
    ],
)
def test_items_can_only_name_trace_files_under_data_traces(item: str) -> None:
    with pytest.raises(ValidationError):
        Playlist.model_validate({"playlist_version": 1, "items": [item]})


def test_the_writer_drops_the_labels_it_was_given(tmp_path: Path) -> None:
    picks = [PlaylistPick(OK, "wikipedia"), PlaylistPick(OK.replace("0123", "4567"), "github")]
    path = tmp_path / "act.json"
    make_playlist(path, picks)
    text = path.read_text(encoding="utf-8")
    assert "wikipedia" not in text and "github" not in text
    assert json.loads(text) == {"playlist_version": 1, "items": [p.rel_path for p in picks]}
