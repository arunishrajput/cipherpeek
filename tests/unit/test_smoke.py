"""Smoke test: every subpackage imports and the CLI answers `version`."""

import importlib
from importlib.metadata import entry_points

import pytest
from typer.testing import CliRunner

import cipherpeek
from cipherpeek.cli import app

SUBPACKAGES = [
    "common",
    "tunnel",
    "capture",
    "observer",
    "collector",
    "features",
    "models",
    "eval",
    "console",
]


@pytest.mark.parametrize("name", SUBPACKAGES)
def test_subpackage_imports_and_documents_itself(name: str) -> None:
    module = importlib.import_module(f"cipherpeek.{name}")
    assert module.__doc__, f"cipherpeek.{name} needs a docstring stating its responsibility"
    assert "Import rules" in module.__doc__


def test_cli_version() -> None:
    result = CliRunner().invoke(app, ["version"])
    assert result.exit_code == 0
    assert result.output.strip() == f"cipherpeek {cipherpeek.__version__}"


def test_console_script_points_at_cli_app() -> None:
    scripts = {ep.name: ep.value for ep in entry_points(group="console_scripts")}
    assert scripts.get("cipherpeek") == "cipherpeek.cli:app"
