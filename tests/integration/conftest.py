"""Integration fixtures: the Docker stack (`make test-int` starts it with the `test` profile)."""

import importlib.util
from types import ModuleType

import httpx
import pytest
from stackutil import ORIGIN, socks_client, tunnel_up, wait_for

from cipherpeek.common.paths import repo_root


@pytest.fixture(scope="session")
def origin() -> ModuleType:
    """tests/integration/origin/server.py, imported by path for FILES/ASSETS/content()."""
    path = repo_root() / "tests" / "integration" / "origin" / "server.py"
    spec = importlib.util.spec_from_file_location("cipherpeek_test_origin", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session", autouse=True)
def stack() -> None:
    try:
        wait_for(tunnel_up, 30, "the client's tunnel (/health 200)")
        with socks_client() as http:
            assert http.get(f"{ORIGIN}/health").text == "ok"
    except (AssertionError, httpx.HTTPError) as exc:
        pytest.fail(f"Docker stack not ready ({exc}). Run `make test-int`, which starts it.")
