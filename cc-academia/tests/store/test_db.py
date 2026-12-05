"""Tests for academia.store.db."""

from __future__ import annotations

from academia.store import db


def test_schema_is_idempotent(tmp_path):
    path = tmp_path / "x.db"
    db.initialize(path)
    db.initialize(path)
    assert db.table_counts(path)["papers"] == 0
