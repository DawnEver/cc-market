"""Fixtures shared by the knowledge tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from knowledge_tree import cleanup, profile, tmp_tree


@pytest.fixture()
def project_dir():
    made: list[Path] = []

    def make(rows, files=None):
        d = tmp_tree({".academia/profile.tsv": profile(rows), **(files or {})})
        made.append(d)
        return d

    yield make
    for d in made:
        cleanup(d)
