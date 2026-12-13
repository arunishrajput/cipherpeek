"""Integration fixtures: the Docker stack (`make test-int` starts it with the `test` profile)."""

from types import ModuleType

import pytest
from stackutil import origin_module, require_stack


@pytest.fixture(scope="session")
def origin() -> ModuleType:
    return origin_module()


@pytest.fixture(scope="session", autouse=True)
def stack() -> None:
    require_stack()
