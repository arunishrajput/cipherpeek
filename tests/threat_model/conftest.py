"""Threat-model tests. Most are static and run in `make test`. The ones marked `integration` need
the Docker stack (`make test-int`) and reuse the helpers in tests/integration/stackutil.py.
"""

import sys
from pathlib import Path
from types import ModuleType

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "integration"))


@pytest.fixture(scope="session")
def origin() -> ModuleType:
    from stackutil import origin_module

    return origin_module()


@pytest.fixture(autouse=True)
def _stack_for_integration_tests(request: pytest.FixtureRequest) -> None:
    if request.node.get_closest_marker("integration") is not None:
        from stackutil import require_stack

        require_stack()
