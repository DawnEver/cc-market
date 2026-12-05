"""Direct writes to the Zotero SQLite database, the second sync backend (Zotero must be closed)."""

from __future__ import annotations

import hashlib
import shutil
import sqlite3
import uuid
from datetime import datetime
from pathlib import Path

# ── Zotero schema constants ──────────────────────────────────────────
ITEM_TYPE_JOURNAL = 22
CREATOR_TYPE_AUTHOR = 8
F_TITLE = 1
F_ABSTRACT = 2
F_DATE = 6
F_URL = 13
F_ACCESS_DATE = 14
F_VOLUME = 19
F_PAGES = 32
F_PUBLICATION = 38
F_DOI = 59
F_ISSUE = 76

ZOTERO_DB = Path.home() / "Zotero" / "zotero.sqlite"


# ── SQLite helpers ────────────────────────────────────────────────────


def _zotero_key() -> str:
    raw = uuid.uuid4().hex.encode()
    return hashlib.md5(raw, usedforsecurity=False).hexdigest()[:8].upper()


def _ensure_value(conn: sqlite3.Connection, value: str) -> int:
    c = conn.cursor()
    c.execute("SELECT valueID FROM itemDataValues WHERE value=?", (value,))
    if row := c.fetchone():
        return row[0]
    c.execute("INSERT INTO itemDataValues (value) VALUES (?)", (value,))
    return c.lastrowid


def _set_field(conn: sqlite3.Connection, item_id: int, field_id: int, value: str) -> None:
    if not value:
        return
    vid = _ensure_value(conn, value)
    conn.execute(
        "INSERT INTO itemData (itemID, fieldID, valueID) VALUES (?, ?, ?)", (item_id, field_id, vid)
    )


def _add_creator(
    conn: sqlite3.Connection,
    item_id: int,
    full_name: str,
    order_index: int,
    creator_type: int = CREATOR_TYPE_AUTHOR,
) -> None:
    name = full_name.strip()
    if not name:
        return
    if "," in name:
        last, _, first = name.partition(",")
        last = last.strip()
        first = first.strip()
    else:
        parts = name.split()
        first = " ".join(parts[:-1]) if len(parts) >= 2 else ""
        last = parts[-1] if parts else name
    c = conn.cursor()
    c.execute("SELECT creatorID FROM creators WHERE firstName=? AND lastName=?", (first, last))
    row = c.fetchone()
    cid = (
        row[0]
        if row
        else (
            c.execute("INSERT INTO creators (firstName, lastName) VALUES (?, ?)", (first, last))
            or c.lastrowid
        )
    )
    c.execute(
        "INSERT INTO itemCreators (itemID, creatorID, creatorTypeID, orderIndex) "
        "VALUES (?, ?, ?, ?)",
        (item_id, cid, creator_type, order_index),
    )


def _storage_dir() -> Path:
    import glob as _g

    profiles = _g.glob(str(ZOTERO_DB.parent / "Profiles" / "*"))
    if profiles:
        return Path(profiles[0]) / "storage"
    s = ZOTERO_DB.parent / "storage"
    if s.exists():
        return s
    raise FileNotFoundError("Cannot find Zotero storage directory")


def sqlite_add_paper(
    conn: sqlite3.Connection,
    *,
    title: str,
    authors: list[str] | None = None,
    abstract: str = "",
    year: int | None = None,
    venue: str = "",
    doi: str = "",
    url: str = "",
    pdf_path: str | None = None,
    item_type: int = ITEM_TYPE_JOURNAL,
) -> tuple[int, str]:
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    zkey = _zotero_key()
    c = conn.cursor()
    c.execute(
        "INSERT INTO items (itemTypeID, key, libraryID, dateAdded, dateModified, "
        "clientDateModified, version) VALUES (?, ?, ?, ?, ?, ?, 0)",
        (item_type, zkey, 1, now, now, now),
    )
    item_id = c.lastrowid
    for fid, val in [
        (F_TITLE, title),
        (F_ABSTRACT, abstract),
        (F_DATE, str(year) if year else ""),
        (F_PUBLICATION, venue),
        (F_DOI, doi),
        (F_URL, url),
        (F_ACCESS_DATE, now[:10]),
    ]:
        _set_field(conn, item_id, fid, val)
    if authors:
        for i, a in enumerate(authors):
            _add_creator(conn, item_id, a, i)
    if pdf_path and Path(pdf_path).exists():
        pf = Path(pdf_path)
        pdf_key = _zotero_key()
        c.execute(
            "INSERT INTO items (itemTypeID, key, libraryID, dateAdded, dateModified, "
            "clientDateModified, version) VALUES (?, ?, ?, ?, ?, ?, 0)",
            (3, pdf_key, 1, now, now, now),
        )
        aid = c.lastrowid
        c.execute(
            "INSERT INTO itemAttachments (itemID, parentItemID, linkMode, "
            "contentType, path, syncState) VALUES (?, ?, 0, 'application/pdf', ?, 0)",
            (aid, item_id, f"storage:{pf.name}"),
        )
        _set_field(conn, aid, 1, pf.name)
        storage = _storage_dir() / pdf_key
        storage.mkdir(parents=True, exist_ok=True)
        dest = storage / pf.name
        if not dest.exists():
            shutil.copy2(pf, dest)
    return item_id, zkey


def sqlite_add_to_collection(conn: sqlite3.Connection, item_id: int, collection_id: int) -> None:
    c = conn.cursor()
    c.execute("SELECT MAX(orderIndex) FROM collectionItems WHERE collectionID=?", (collection_id,))
    row = c.fetchone()
    c.execute(
        "INSERT INTO collectionItems (collectionID, itemID, orderIndex) VALUES (?, ?, ?)",
        (collection_id, item_id, (row[0] or 0) + 1),
    )


def sqlite_find_or_create_collection(conn: sqlite3.Connection, name: str) -> int:
    c = conn.cursor()
    c.execute(
        "SELECT collectionID FROM collections WHERE collectionName=? AND libraryID=?", (name, 1)
    )
    if row := c.fetchone():
        return row[0]
    c.execute(
        "INSERT INTO collections (collectionName, libraryID, version) VALUES (?, ?, 0)", (name, 1)
    )
    return c.lastrowid


def sqlite_available() -> bool:
    try:
        conn = sqlite3.connect(str(ZOTERO_DB))
        conn.execute("SELECT 1 FROM items LIMIT 1")
        conn.close()
        return True
    except sqlite3.OperationalError:
        return False
