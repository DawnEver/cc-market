"""Shared store fixtures: a fresh database per test."""

from __future__ import annotations

import pytest

from academia.store import db


@pytest.fixture()
def conn(tmp_path):
    connection = db.connect(tmp_path / "test.db")
    yield connection
    connection.close()
