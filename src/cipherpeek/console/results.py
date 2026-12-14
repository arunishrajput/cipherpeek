"""The results view (FR-UI6): cards built from `results/` files at request time.

`configs/console.yaml` lists, per card, a results file, JSON pointers into it and figures. The
values are read from the file on every request, never typed into code or config (CLAUDE.md
rule 2); a missing file or key gives `null`, which the UI shows as "—". Each value carries its
source (`<file>#<pointer>`) and each card its provenance label (LIVE / SIMULATED / REPLAY).
"""

import json
from pathlib import Path
from typing import Any

from cipherpeek.console.config import ResultCard, Results

RESULTS_PREFIX = "results/"
INDEX = "results/index.json"  # written by `cipherpeek eval index` / `make eval` (task 10.2)
PROVENANCE_KEYS = ("experiment", "label", "created_at", "git_sha", "data_hash", "n_traces")


def resolve_pointer(doc: Any, pointer: str) -> Any:
    """RFC 6901. Raises KeyError when the path doesn't exist."""
    if pointer in ("", "/"):
        return doc
    if not pointer.startswith("/"):
        raise KeyError(pointer)
    node = doc
    for raw in pointer[1:].split("/"):
        part = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        else:
            raise KeyError(pointer)
    return node


def _get(doc: Any, pointer: str | None) -> Any:
    if pointer is None or doc is None:
        return None
    try:
        value = resolve_pointer(doc, pointer)
    except KeyError:
        return None
    return value if isinstance(value, str | int | float | bool) else None


def provenance(doc: dict[str, Any]) -> dict[str, Any]:
    """Experiments nest it under `provenance`; dataset reports and checks keep it at the top."""
    block = doc.get("provenance") if isinstance(doc.get("provenance"), dict) else doc
    return {k: block.get(k) for k in PROVENANCE_KEYS if block.get(k) is not None}


def image_url(rel: str) -> str:
    """results/<path> is served by the console at /results/<path>."""
    return "/" + rel


def load_card(card: ResultCard, root: Path) -> dict[str, Any]:
    path = root / card.json_path
    doc: dict[str, Any] | None = None
    error = None
    if path.exists():
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            error = f"unreadable: {exc}"
    else:
        error = "not generated yet"
    return {
        "id": card.id,
        "title": card.title,
        "source": card.json_path,
        "exists": doc is not None,
        "error": error,
        "provenance": provenance(doc) if doc else {},
        "values": [
            {
                "label": v.label,
                "format": v.format,
                "value": _get(doc, v.pointer),
                "plus_minus": _get(doc, v.plus_minus),
                "of": _get(doc, v.of),
                "source": f"{card.json_path}#{v.pointer}",
            }
            for v in card.values
        ],
        "images": [
            {"path": rel, "url": image_url(rel), "exists": (root / rel).exists()}
            for rel in card.images
        ],
    }


def load_cards(results: Results, root: Path) -> list[dict[str, Any]]:
    return [load_card(c, root) for c in results.cards]


def check_paths(results: Results) -> None:
    """Every card reads from results/ only (the console serves nothing else)."""
    for c in results.cards:
        for rel in (c.json_path, *c.images):
            if not rel.startswith(RESULTS_PREFIX) or ".." in Path(rel).parts:
                raise ValueError(f"result card {c.id}: {rel!r} is not under {RESULTS_PREFIX}")


def load_index(root: Path) -> dict[str, Any] | None:
    """results/index.json for the figure gallery (task 10.7), each file with the URL the console
    serves it at and whether it exists right now. None until `make eval` has written it."""
    path = root / INDEX
    if not path.exists():
        return None
    index = json.loads(path.read_text(encoding="utf-8"))
    for group in index.get("groups", []):
        for f in group.get("files", []):
            rel = f.get("path", "")
            ok = rel.startswith(RESULTS_PREFIX) and ".." not in Path(rel).parts
            f["url"] = image_url(rel) if ok else None
            f["exists"] = ok and (root / rel).exists()
    return index
