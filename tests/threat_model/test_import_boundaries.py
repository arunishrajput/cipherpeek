"""THREAT_MODEL §5.5 / ARCHITECTURE §17: the observer path can't reach operator-side code, and only
`capture` touches tshark output or IP addresses. Static (AST) checks plus a fresh-interpreter
check for transitive imports. Never weaken these tests to make a feature pass (CLAUDE.md rule 1).
"""

import ast
import json
import subprocess
import sys
from pathlib import Path

import pytest

import cipherpeek
import cipherpeek.capture

SRC = Path(cipherpeek.__file__).parent
OBSERVER_PATH = ("features", "models", "observer")  # everything downstream of capture
OPERATOR_SIDE = (
    "cipherpeek.tunnel",
    "cipherpeek.collector",
    "cipherpeek.console",
    "cipherpeek.morph",  # P8: Mode 2 sets/templates are built from labels
)
CAPTURE_ONLY_MODULES = ("ipaddress", "subprocess")  # address handling, spawning tshark
CAPTURE_ONLY_WORDS = ("tshark", "dumpcap", "tcpdump")


def modules(package: str) -> list[Path]:
    files = sorted((SRC / package).rglob("*.py"))
    assert files, f"no modules found in {package}"
    return files


def imported_names(path: Path) -> set[str]:
    """Absolute names of everything a module imports (relative imports resolved)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    rel = path.relative_to(SRC.parent).with_suffix("")
    package = list(rel.parts[:-1]) if rel.name != "__init__" else list(rel.parts[:-1])
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package[: len(package) - node.level + 1]
                mod = ".".join([*base, node.module] if node.module else base)
            else:
                mod = node.module or ""
            names.add(mod)
            names.update(f"{mod}.{alias.name}" for alias in node.names)
    return names


def forbidden(names: set[str], prefixes: tuple[str, ...]) -> set[str]:
    return {n for n in names if any(n == p or n.startswith(p + ".") for p in prefixes)}


@pytest.mark.parametrize("package", [*OBSERVER_PATH, "capture"])
def test_observer_path_never_imports_operator_side(package: str) -> None:
    for path in modules(package):
        bad = forbidden(imported_names(path), OPERATOR_SIDE)
        assert not bad, f"{path.relative_to(SRC)} imports {sorted(bad)}"


@pytest.mark.parametrize("package", OBSERVER_PATH)
def test_only_capture_handles_addresses_or_spawns_tshark(package: str) -> None:
    for path in modules(package):
        bad = forbidden(imported_names(path), CAPTURE_ONLY_MODULES)
        assert not bad, f"{path.relative_to(SRC)} imports {sorted(bad)}"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr.startswith("create_subprocess"):
                pytest.fail(f"{path.relative_to(SRC)} spawns a process ({node.attr})")


def _docstrings(tree: ast.Module) -> set[int]:
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                ids.add(id(body[0].value))
    return ids


def test_only_capture_names_capture_tools() -> None:
    for path in sorted(SRC.rglob("*.py")):
        if path.is_relative_to(SRC / "capture"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docs = _docstrings(tree)
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and id(node) not in docs
            ):
                hit = [w for w in CAPTURE_ONLY_WORDS if w in node.value.lower()]
                assert not hit, f"{path.relative_to(SRC)}:{node.lineno} mentions {hit} in code"


def test_common_imports_no_other_subpackage() -> None:
    others = tuple(
        f"cipherpeek.{p.name}"
        for p in SRC.iterdir()
        if p.is_dir() and p.name not in ("common", "__pycache__")
    )
    for path in modules("common"):
        bad = forbidden(imported_names(path), others)
        assert not bad, f"{path.relative_to(SRC)} imports {sorted(bad)}"


def test_capture_public_api_is_minimal() -> None:
    assert set(cipherpeek.capture.__all__) == {
        "CaptureConfig",
        "CaptureError",
        "CaptureStats",
        "IfaceNotFound",
        "TsharkSource",
        "detect_tunnel_iface",
    }  # LineParser (the only code holding endpoint addresses) is deliberately not exported


def test_observer_path_does_not_load_operator_side_transitively() -> None:
    entry = [
        "cipherpeek.capture",
        "cipherpeek.features",
        "cipherpeek.models",
        *[f"cipherpeek.observer.{p.stem}" for p in modules("observer") if p.stem != "__init__"],
    ]
    code = (
        "import importlib, json, sys\n"
        f"for m in {entry!r}: importlib.import_module(m)\n"
        "print(json.dumps(sorted(sys.modules)))\n"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    loaded = set(json.loads(out.stdout))
    assert not forbidden(loaded, OPERATOR_SIDE), sorted(forbidden(loaded, OPERATOR_SIDE))


# The index holds the labels. Only training (`models`) and operator-side code may read it; the
# capture -> segmenter -> features -> live inference path never does (THREAT_MODEL §5.6).
LABEL_READERS = ("cipherpeek.common.index",)
NO_LABELS = ("capture", "features", "observer")


@pytest.mark.parametrize("package", NO_LABELS)
def test_observer_path_never_imports_the_label_index(package: str) -> None:
    for path in modules(package):
        bad = forbidden(imported_names(path), LABEL_READERS)
        assert not bad, f"{path.relative_to(SRC)} imports {sorted(bad)}"


def test_observer_path_does_not_load_the_label_index_transitively() -> None:
    entry = [
        "cipherpeek.capture",
        *[f"cipherpeek.features.{p.stem}" for p in modules("features") if p.stem != "__init__"],
        *[f"cipherpeek.observer.{p.stem}" for p in modules("observer") if p.stem != "__init__"],
    ]
    code = (
        "import importlib, json, sys\n"
        f"for m in {entry!r}: importlib.import_module(m)\n"
        "print(json.dumps(sorted(sys.modules)))\n"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    loaded = set(json.loads(out.stdout))
    assert not forbidden(loaded, LABEL_READERS), sorted(forbidden(loaded, LABEL_READERS))
