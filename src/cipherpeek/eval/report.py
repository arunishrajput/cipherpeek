"""`cipherpeek report` (task 10.4): `docs/RESULTS.md`, generated from `results/**.json`.

The Jinja template (`templates/RESULTS.md.j2`) holds the prose and the table layout; every number
comes from a results JSON through one of the formatting filters below, never from the template
(CLAUDE.md rule 2). `tests/unit/test_results_md.py` checks that every number in RESULTS.md
appears in some results JSON, and that the committed file equals a fresh render. The output
carries no timestamps, so it changes only when a result does.

Other inputs: the limitations of `docs/THREAT_MODEL.md` §8 (copied verbatim) and the reference
list of `docs/references.bib`.
"""

import json
import re
from functools import cache
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from cipherpeek.common.paths import repo_root

TEMPLATE_DIR = Path(__file__).parent / "templates"
TEMPLATE = "RESULTS.md.j2"
OUT = "docs/RESULTS.md"
MISSING = "—"
# Quoted text that is not a result (THREAT_MODEL §8, the reference list): the number-provenance
# test skips what lies between these markers.
NOT_RESULTS_BEGIN = "<!-- begin: quoted text, not results -->"
NOT_RESULTS_END = "<!-- end: quoted text -->"


# --- formatting filters (the only way a number reaches RESULTS.md) ------------------------------


def _num(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    return float(v)


def fixed(v: Any, d: int = 4) -> str:
    x = _num(v)
    return MISSING if x is None else f"{x:.{d}f}"


def plus_minus(mean: Any, std: Any, d: int = 4) -> str:
    return f"{fixed(mean, d)} ± {fixed(std, d)}"


def signed(v: Any, d: int = 4) -> str:
    x = _num(v)
    return MISSING if x is None else f"{x:+.{d}f}"


def pct(v: Any, d: int = 1, sign: bool = True) -> str:
    """A ratio as a percentage: 6.82 -> "+682.3 %"."""
    x = _num(v)
    if x is None:
        return MISSING
    return f"{x * 100:+.{d}f} %" if sign else f"{x * 100:.{d}f} %"


def ms(v: Any, d: int = 2) -> str:
    x = _num(v)
    return MISSING if x is None else f"{x:.{d}f} ms"


def integer(v: Any) -> str:
    if v is None:
        return MISSING
    if isinstance(v, float) and not v.is_integer():
        raise ValueError(f"not an integer: {v}")
    return f"{int(v):,}"


def short_hash(v: Any, n: int = 8) -> str:
    return MISSING if not v else f"`{str(v)[:n]}`"


# --- inputs --------------------------------------------------------------------------------------


class Results:
    """results/ JSON files by repo-relative path, loaded once."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def exists(self, rel: str) -> bool:
        return (self.root / rel).exists()

    @cache  # noqa: B019 - one Results per render
    def load(self, rel: str) -> Any:
        path = self.root / rel
        if not path.exists():
            raise FileNotFoundError(f"{rel} is missing: run `make eval` first")
        return json.loads(path.read_text(encoding="utf-8"))


def threat_model_limits(root: Path) -> list[str]:
    """The bullets of docs/THREAT_MODEL.md §8, verbatim."""
    text = (root / "docs" / "THREAT_MODEL.md").read_text(encoding="utf-8")
    m = re.search(r"^## 8\..*?\n(.*?)(?=^## )", text, re.S | re.M)
    if not m:
        raise ValueError("docs/THREAT_MODEL.md has no §8")
    return [ln[2:].strip() for ln in m.group(1).splitlines() if ln.startswith("- ")]


def _bib_value(body: str, start: int) -> tuple[str, int]:
    """A `{...}` value with nested braces, from `start` (at the opening brace)."""
    depth, i = 0, start
    while i < len(body):
        if body[i] == "{":
            depth += 1
        elif body[i] == "}":
            depth -= 1
            if depth == 0:
                return body[start + 1 : i], i + 1
        i += 1
    raise ValueError("unbalanced braces in docs/references.bib")


def parse_bib(text: str) -> list[dict[str, str]]:
    """The entries of our own docs/references.bib (brace-delimited fields only)."""
    entries = []
    for m in re.finditer(r"@(\w+)\{([^,]+),", text):
        start = m.end()
        nxt = text.find("\n@", start)
        body = text[start : nxt if nxt != -1 else len(text)]
        fields: dict[str, str] = {"type": m.group(1).lower(), "key": m.group(2).strip()}
        for f in re.finditer(r"(\w+)\s*=\s*\{", body):
            value, _ = _bib_value(body, f.end() - 1)
            fields[f.group(1).lower()] = re.sub(
                r"\s+", " ", value.replace("{", "").replace("}", "")
            )
        entries.append(fields)
    return entries


def reference_lines(root: Path) -> list[str]:
    out = []
    for e in parse_bib((root / "docs" / "references.bib").read_text(encoding="utf-8")):
        authors = e["author"].split(" and ")
        names = ", ".join(a.split(",")[0].strip() for a in authors[:3])
        names += " et al" if len(authors) > 3 else ""
        venue = e.get("booktitle") or "arXiv preprint"
        extra = [f"arXiv:{e['eprint']}"] if "eprint" in e else []
        extra += [f"doi:{e['doi']}"] if "doi" in e else []
        tail = f" ({'; '.join(extra)})" if extra else ""
        out.append(f"`{e['key']}`: {names}. *{e['title']}*. {venue}, {e['year']}.{tail}")
    return out


# --- render --------------------------------------------------------------------------------------


def render(root: Path | None = None) -> str:
    root = root or repo_root()
    env = Environment(
        loader=FileSystemLoader(TEMPLATE_DIR),
        undefined=StrictUndefined,
        keep_trailing_newline=True,
        trim_blocks=True,
        lstrip_blocks=True,
        autoescape=False,  # noqa: S701 - Markdown, not HTML
    )
    env.filters.update(
        f=fixed, pm=plus_minus, signed=signed, pct=pct, ms=ms, n=integer, h=short_hash
    )
    res = Results(root)
    return env.get_template(TEMPLATE).render(
        J=res.load,
        exists=res.exists,
        limits=threat_model_limits(root),
        references=reference_lines(root),
        quote_begin=NOT_RESULTS_BEGIN,
        quote_end=NOT_RESULTS_END,
    )


def write(root: Path | None = None) -> Path:
    root = root or repo_root()
    out = root / OUT
    out.write_text(render(root), encoding="utf-8")
    return out
