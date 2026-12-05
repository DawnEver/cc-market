"""Fixtures shared across the referee tests."""

from __future__ import annotations

import pytest

from academia.referee import scholarone
from academia.store import db
from conftest import FIXTURE_DIR

from .pipeline_stubs import StubSource


@pytest.fixture()
def conn(tmp_path):
    connection = db.connect(tmp_path / "c.db")
    yield connection
    connection.close()


@pytest.fixture()
def isolated_env(tmp_path, monkeypatch):
    monkeypatch.setenv("ACADEMIA_DATA_ROOT", str(tmp_path / "workspaces"))
    monkeypatch.setenv("ACADEMIA_DB", str(tmp_path / "data" / "academia.db"))
    monkeypatch.delenv("ACADEMIA_CONFIG_DIR", raising=False)


@pytest.fixture()
def stub_sources(monkeypatch):
    source = StubSource()
    monkeypatch.setattr("academia.cli.referee.common.sources", lambda names: [source])
    return source


@pytest.fixture(scope="module")
def page() -> scholarone.AssignPage:
    return scholarone.parse(
        (FIXTURE_DIR / "scholarone_assign_reviewers.html").read_text(encoding="utf-8")
    )
