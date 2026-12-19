"""Task 10.4: docs/RESULTS.md is generated, and every number in it comes from a results JSON.

1. Every number in RESULTS.md (outside code spans, link targets and the quoted THREAT_MODEL /
   reference blocks) appears in some `results/**.json`, at the precision printed: "0.5556" must
   be some value rounded to 4 decimals, "+682.3 %" some ratio × 100 rounded to 1 decimal, an
   integer some integral value. Small structural integers ("Exp 1", "top-3") pass trivially;
   the measured values are what this pins down.
2. The committed RESULTS.md equals a fresh render, so it was generated, not edited.
3. The template's own text contains no numbers outside a small list of names (Exp 1, Mode 2,
   top-1, §3.4, ...): numbers only enter through `{{ ... }}` from JSON.
"""

import json
import re
from pathlib import Path

import pytest

from cipherpeek.common.paths import repo_root
from cipherpeek.eval import report

ROOT = repo_root()
NUMBER = re.compile(r"(?<![\w.§])[+-]?(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(\s?%)?")


def _numbers(doc: object) -> list[float]:
    out: list[float] = []
    stack = [doc]
    while stack:
        x = stack.pop()
        if isinstance(x, dict):
            stack.extend(x.values())
        elif isinstance(x, list):
            stack.extend(x)
        elif isinstance(x, int | float) and not isinstance(x, bool):
            out.append(float(x))
    return out


@pytest.fixture(scope="module")
def corpus() -> dict[str, set[str]]:
    values: set[float] = set()
    for p in (ROOT / "results").rglob("*.json"):
        values.update(_numbers(json.loads(p.read_text(encoding="utf-8"))))
    plain = {f"{abs(v):.{d}f}" for v in values for d in range(1, 5)}
    percent = {f"{abs(v) * 100:.{d}f}" for v in values for d in range(0, 4)}
    integers = {str(int(abs(v))) for v in values if v.is_integer()}
    return {"plain": plain, "percent": percent, "int": integers}


def checked_text(md: str) -> str:
    """RESULTS.md without quoted blocks, code spans, link targets and HTML comments."""
    md = re.sub(
        re.escape(report.NOT_RESULTS_BEGIN) + ".*?" + re.escape(report.NOT_RESULTS_END),
        "",
        md,
        flags=re.S,
    )
    md = re.sub(r"<!--.*?-->", "", md, flags=re.S)
    md = re.sub(r"`[^`\n]*`", "", md)
    return re.sub(r"\]\([^)]*\)", "]", md)


def unbacked(md: str, corpus: dict[str, set[str]]) -> list[str]:
    bad = []
    for m in NUMBER.finditer(checked_text(md)):
        whole, frac, pct = m.group(1).replace(",", ""), m.group(2), m.group(3)
        if pct:
            ok = whole + (frac or "") in corpus["percent"]
        elif frac:
            ok = whole + frac in corpus["plain"]
        else:
            ok = str(int(whole)) in corpus["int"]
        if not ok:
            bad.append(m.group(0))
    return bad


def test_every_number_in_results_md_is_in_a_results_json(corpus: dict[str, set[str]]) -> None:
    md = (ROOT / report.OUT).read_text(encoding="utf-8")
    assert NUMBER.search(checked_text(md)), "no numbers found: the checker would be vacuous"
    assert unbacked(md, corpus) == []


def test_the_checker_catches_a_typed_number(corpus: dict[str, set[str]]) -> None:
    md = "top-1 0.123456789 | BO +123456.7 % | n 98765431 | `code 0.111` | [x](../r/9.99.png)"
    assert unbacked(md, corpus) == ["0.123456789", "+123456.7 %", "98765431"]


def test_committed_results_md_is_a_fresh_render() -> None:
    committed = (ROOT / report.OUT).read_text(encoding="utf-8")
    assert committed == report.render(ROOT), "run `uv run cipherpeek report` (or `make eval`)"


ALLOWED_IN_TEMPLATE = re.compile(
    r"Exp [1-5]|Mode [0-2]|[Tt]op-[13]|§\d+(\.\d+)?|F1|ADR-\d{3}|1/K|\bS[1-3]\b|\bp(50|95)\b"
)


def test_template_text_has_no_numbers() -> None:
    text = (report.TEMPLATE_DIR / report.TEMPLATE).read_text(encoding="utf-8")
    text = re.sub(r"\{\{.*?\}\}|\{%.*?%\}|\{#.*?#\}", "", text, flags=re.S)
    text = re.sub(r"`[^`\n]*`", "", text)
    text = re.sub(r"\]\([^)]*\)", "]", text)
    text = ALLOWED_IN_TEMPLATE.sub("", text)
    assert re.findall(r"\d+", text) == []


def test_bib_parses_every_entry_with_title_author_year() -> None:
    entries = report.parse_bib((ROOT / "docs" / "references.bib").read_text(encoding="utf-8"))
    assert len(entries) >= 10
    for e in entries:
        assert {"title", "author", "year"} <= e.keys(), e["key"]
    keys = [e["key"] for e in entries]
    assert len(keys) == len(set(keys))


def test_formatters() -> None:
    assert report.fixed(0.55556) == "0.5556"
    assert report.plus_minus(0.5, 0.06874) == "0.5000 ± 0.0687"
    assert report.pct(6.8234) == "+682.3 %"
    assert report.pct(-0.0078, 1) == "-0.8 %"
    assert report.pct(0.9, 0, sign=False) == "90 %"
    assert report.integer(792813) == "792,813"
    assert report.fixed(None) == report.MISSING
    with pytest.raises(ValueError):
        report.integer(1.5)


def test_threat_model_limits_are_quoted_verbatim() -> None:
    limits = report.threat_model_limits(ROOT)
    text = (ROOT / "docs" / "THREAT_MODEL.md").read_text(encoding="utf-8")
    assert limits and all(f"- {line}" in text for line in limits)


def test_render_fails_loudly_when_a_result_is_missing(tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    for f in ("THREAT_MODEL.md", "references.bib"):
        (tmp_path / "docs" / f).write_text((ROOT / "docs" / f).read_text(encoding="utf-8"))
    with pytest.raises(FileNotFoundError, match="make eval"):
        report.render(tmp_path)


def test_poster_notes_hold_no_numbers() -> None:
    """docs/POSTER_NOTES.md refers to numbers (RESULTS.md section + JSON pointer), never copies
    them; paths and pointers in code spans are fine."""
    text = (ROOT / "docs" / "POSTER_NOTES.md").read_text(encoding="utf-8")
    text = re.sub(r"`[^`\n]*`", "", text)
    text = re.sub(r"\]\([^)]*\)", "]", text)
    text = ALLOWED_IN_TEMPLATE.sub("", text)
    text = re.sub(r"Act [1-3]", "", text)
    assert re.findall(r"\d+", text) == []


def test_readme_results_table_matches_the_results() -> None:
    """The README's headline table (the only numbers it quotes) equals the results JSON."""

    def j(rel: str) -> dict:
        return json.loads((ROOT / "results" / rel).read_text(encoding="utf-8"))

    def acc(mean: float, std: float) -> str:
        return report.plus_minus(mean, std, 3)

    e1, e2, e3 = j("exp1/metrics.json"), j("exp2/metrics.json"), j("exp3/metrics.json")
    point = e3["points"]["K3-P2-D500-q1"]
    interleaved = j("exp3/overhead_interleaved.json")["modes"]
    bo1 = report.pct(j("exp2/overhead_m1.json")["summary"]["bo_total"]["mean_over_sites"], 0)
    bo2 = report.pct(point["overhead_vs_m0"]["summary"]["bo_total"]["mean_over_sites"], 0)
    to1, to2 = (
        report.pct(interleaved[tag]["summary"]["to_page_load"]["mean_over_sites"], 0)
        for tag in ("m1-62992b9a", point["mode_tag"])
    )
    m0, static, aware = (
        acc(r["mean"]["top1"], r["std"]["top1"])
        for r in (
            e1["results"]["rf"]["full"],
            e2["results"]["rf"]["zero_shot"],
            e2["results"]["rf"]["aware"],
        )
    )
    m2 = acc(point["privacy"]["top1"], point["privacy_std"]["top1"])
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for row in (
        f"| **0 · Off** | trained on Mode 0 | {m0} | reference | reference |",
        f"| **1 · Padding** | not retrained | {static} | {bo1} | {to1} |",
        f"| **1 · Padding** | retrained on Mode 1 | {aware} | {bo1} | {to1} |",
        f"| **2 · Morphing** | retrained on Mode 2 | {m2} | {bo2} | {to2} |",
    ):
        assert row in readme
    chance = report.fixed(e1["controls"]["shuffled_labels"]["chance_top1"], 3)
    within, third = (
        report.fixed(v, 3) for v in (point["privacy"]["within_set"], point["chance_within_set"])
    )
    assert f"right {chance} of the time" in readme
    assert f"it scores {within}, where chance is {third}" in readme
    assert point["privacy"]["set_level"] == 1.0  # "finds the right group every time"
