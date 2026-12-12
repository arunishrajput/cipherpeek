"""Apply the pytest marker for each test folder, so a test can't skip its marker by accident."""

from pathlib import Path

import pytest

_FOLDER_MARKERS = {
    "unit": "unit",
    "threat_model": "threat_model",
    "integration": "integration",
    "live": "live",
}


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    tests_root = Path(__file__).parent
    for item in items:
        folder = Path(item.fspath).relative_to(tests_root).parts[0]
        marker = _FOLDER_MARKERS.get(folder)
        if marker is not None:
            item.add_marker(getattr(pytest.mark, marker))
