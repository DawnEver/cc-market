"""Session teardown for the check tests: removes the temporary projects prose_configs created."""

from __future__ import annotations

import sys

import pytest

from knowledge_tree import cleanup


@pytest.fixture(scope="session", autouse=True)
def _cleanup_prose_projects():
    yield
    configs = sys.modules.get(f"{__package__}.prose_configs")
    for d in configs.DIRS if configs else ():
        cleanup(d)
