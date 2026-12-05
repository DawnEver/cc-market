"""Tests for academia.read.zotero.sqlite against an in-memory Zotero-shaped schema."""

from __future__ import annotations

import sqlite3

from academia.read.zotero import sqlite as zsqlite


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        """
        CREATE TABLE collections (
            collectionID INTEGER PRIMARY KEY, collectionName TEXT, libraryID INT, version INT
        );
        CREATE TABLE collectionItems (collectionID INT, itemID INT, orderIndex INT);
        """
    )
    return conn


def test_find_or_create_collection_reuses_an_existing_name():
    conn = _db()
    first = zsqlite.sqlite_find_or_create_collection(conn, "review")
    assert zsqlite.sqlite_find_or_create_collection(conn, "review") == first
    assert zsqlite.sqlite_find_or_create_collection(conn, "other") != first


def test_add_to_collection_appends_in_order():
    conn = _db()
    cid = zsqlite.sqlite_find_or_create_collection(conn, "review")
    zsqlite.sqlite_add_to_collection(conn, 10, cid)
    zsqlite.sqlite_add_to_collection(conn, 11, cid)
    rows = conn.execute(
        "SELECT itemID, orderIndex FROM collectionItems ORDER BY orderIndex"
    ).fetchall()
    assert rows == [(10, 1), (11, 2)]


def test_sqlite_unavailable_without_a_zotero_database(monkeypatch, tmp_path):
    monkeypatch.setattr(zsqlite, "ZOTERO_DB", tmp_path / "missing" / "zotero.sqlite")
    assert zsqlite.sqlite_available() is False
