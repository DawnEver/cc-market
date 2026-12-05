"""Manuscripts and their runs: authors, scores, COI, invitations, review records, editorial imports.

Everything here is upsert-or-append. A second run over the same topic must enrich
what is already there rather than duplicate it — that is the entire value of
keeping a local database instead of re-querying every time.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence
from typing import Any

from academia.core.models import (
    utcnow,
)

# -------------------------------------------------------- runs and verdicts


def create_manuscript(
    conn: sqlite3.Connection,
    *,
    ms_id: str,
    journal: str,
    title_hash: str,
    origin_countries: Sequence[str],
) -> str:
    conn.execute(
        """
        INSERT INTO manuscripts (ms_id, journal, title_hash, origin_countries, created_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(ms_id) DO UPDATE SET
            journal          = excluded.journal,
            origin_countries = excluded.origin_countries
        """,
        (ms_id, journal or None, title_hash, ",".join(origin_countries), utcnow()),
    )
    return ms_id


def add_manuscript_author(
    conn: sqlite3.Connection,
    ms_id: str,
    *,
    name: str,
    affiliation: str = "",
    country: str = "",
    person_id: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO manuscript_authors (ms_id, person_id, name, affiliation, country)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(ms_id, name) DO UPDATE SET
            person_id   = coalesce(excluded.person_id, manuscript_authors.person_id),
            affiliation = coalesce(nullif(excluded.affiliation, ''), manuscript_authors.affiliation),
            country     = coalesce(nullif(excluded.country, ''), manuscript_authors.country)
        """,
        (ms_id, person_id, name, affiliation or None, country or None),
    )


def manuscript_authors(conn: sqlite3.Connection, ms_id: str) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM manuscript_authors WHERE ms_id = ?", (ms_id,)).fetchall()


def create_run(conn: sqlite3.Connection, *, run_id: str, ms_id: str, config_hash: str = "") -> str:
    conn.execute(
        "INSERT OR REPLACE INTO runs (run_id, ms_id, created_at, config_hash) VALUES (?, ?, ?, ?)",
        (run_id, ms_id, utcnow(), config_hash or None),
    )
    return run_id


def record_score(
    conn: sqlite3.Connection,
    run_id: str,
    person_id: str,
    score: float,
    components: dict[str, Any],
) -> None:
    conn.execute(
        """
        INSERT INTO candidate_scores (run_id, person_id, score, components_json)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(run_id, person_id) DO UPDATE SET
            score = excluded.score, components_json = excluded.components_json
        """,
        (run_id, person_id, score, json.dumps(components, ensure_ascii=False)),
    )


def record_coi(
    conn: sqlite3.Connection,
    run_id: str,
    person_id: str,
    *,
    rule: str,
    status: str,
    evidence: dict[str, Any],
) -> None:
    conn.execute(
        """
        INSERT INTO coi_evidence (run_id, person_id, rule, status, evidence_json, checked_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(run_id, person_id, rule) DO UPDATE SET
            status = excluded.status, evidence_json = excluded.evidence_json, checked_at = excluded.checked_at
        """,
        (run_id, person_id, rule, status, json.dumps(evidence, ensure_ascii=False), utcnow()),
    )


def coi_for(conn: sqlite3.Connection, run_id: str, person_id: str) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM coi_evidence WHERE run_id = ? AND person_id = ?", (run_id, person_id)
    ).fetchall()


def record_invitation(
    conn: sqlite3.Connection,
    person_id: str,
    ms_id: str,
    *,
    invited_at: str = "",
    responded: bool | None = None,
    accepted: bool | None = None,
    note: str = "",
) -> None:
    """Reviewer history is what makes the second manuscript cheaper than the first."""
    conn.execute(
        """
        INSERT INTO review_history (person_id, ms_id, invited_at, responded, accepted, quality_note)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(person_id, ms_id) DO UPDATE SET
            responded    = coalesce(excluded.responded, review_history.responded),
            accepted     = coalesce(excluded.accepted, review_history.accepted),
            quality_note = coalesce(nullif(excluded.quality_note, ''), review_history.quality_note)
        """,
        (
            person_id,
            ms_id,
            invited_at or utcnow(),
            None if responded is None else int(responded),
            None if accepted is None else int(accepted),
            note or None,
        ),
    )


def invitation_history(conn: sqlite3.Connection, person_id: str) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM review_history WHERE person_id = ? ORDER BY invited_at DESC", (person_id,)
    ).fetchall()


def review_response(conn: sqlite3.Connection, person_id: str, ms_id: str) -> sqlite3.Row | None:
    """``responded``/``accepted`` of this person's invitation to this manuscript."""
    return conn.execute(
        "SELECT responded, accepted FROM review_history WHERE person_id = ? AND ms_id = ?",
        (person_id, ms_id),
    ).fetchone()


# --------------------------------------------------------- reviewing record


def set_review_record(
    conn: sqlite3.Connection,
    person_id: str,
    reviews: Sequence[dict[str, Any]],
    *,
    source: str,
    source_url: str = "",
) -> None:
    """Replace one person's public reviews from one source, and note the check.

    Replaced rather than merged: the source states the whole list, so a review
    the person has since hidden must not linger here.
    """
    conn.execute(
        "DELETE FROM person_reviews WHERE person_id = ? AND source = ?", (person_id, source)
    )
    conn.executemany(
        "INSERT OR REPLACE INTO person_reviews "
        "(person_id, review_key, group_id, journal, completed, source) VALUES (?, ?, ?, ?, ?, ?)",
        [
            (
                person_id,
                str(item["review_key"]),
                item.get("group_id") or None,
                item.get("journal") or None,
                item.get("completed") or None,
                source,
            )
            for item in reviews
        ],
    )
    conn.execute(
        "INSERT INTO person_review_checks (person_id, source, source_url, checked_at) "
        "VALUES (?, ?, ?, ?) ON CONFLICT(person_id) DO UPDATE SET source = excluded.source, "
        "source_url = excluded.source_url, checked_at = excluded.checked_at",
        (person_id, source, source_url or None, utcnow()),
    )


def review_record(
    conn: sqlite3.Connection, person_id: str
) -> tuple[sqlite3.Row | None, list[sqlite3.Row]]:
    """The check (``None`` = never read) and the reviews it found."""
    check = conn.execute(
        "SELECT * FROM person_review_checks WHERE person_id = ?", (person_id,)
    ).fetchone()
    rows = conn.execute(
        "SELECT * FROM person_reviews WHERE person_id = ? ORDER BY completed DESC",
        (person_id,),
    ).fetchall()
    return check, rows


# ------------------------------------------------- editorial-system imports


_MS_ROW_STATEMENTS: dict[str, tuple[str, str, str]] = {
    "locator_suggestions": (
        "SELECT * FROM locator_suggestions WHERE ms_id = ? ORDER BY position",
        "DELETE FROM locator_suggestions WHERE ms_id = ?",
        "INSERT OR REPLACE INTO locator_suggestions "
        "(ms_id, person_id, position, match_method, data_json, imported_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
    ),
    "editorial_invitations": (
        "SELECT * FROM editorial_invitations WHERE ms_id = ? ORDER BY position",
        "DELETE FROM editorial_invitations WHERE ms_id = ?",
        "INSERT OR REPLACE INTO editorial_invitations "
        "(ms_id, person_id, position, match_method, data_json, imported_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
    ),
}


def _ms_row_statements(table: str) -> tuple[str, str, str]:
    """The literal (select, delete, insert) statements for *table*; never interpolated."""
    if table not in _MS_ROW_STATEMENTS:
        raise ValueError(f"no manuscript-row table {table!r}; known: {sorted(_MS_ROW_STATEMENTS)}")
    return _MS_ROW_STATEMENTS[table]


def _replace_ms_rows(
    conn: sqlite3.Connection, table: str, ms_id: str, rows: Sequence[dict[str, Any]]
) -> None:
    """Replace one manuscript's rows in *table*."""
    _select_sql, delete_sql, insert_sql = _ms_row_statements(table)
    conn.execute(delete_sql, (ms_id,))
    now = utcnow()
    conn.executemany(
        insert_sql,
        [
            (
                ms_id,
                row["person_id"],
                row["position"],
                row["match_method"],
                json.dumps(row["data"], ensure_ascii=False),
                now,
            )
            for row in rows
        ],
    )


def _ms_rows(conn: sqlite3.Connection, table: str, ms_id: str) -> list[dict[str, Any]]:
    return [
        {
            "person_id": row["person_id"],
            "position": row["position"],
            "match_method": row["match_method"],
            "data": json.loads(row["data_json"]),
        }
        for row in conn.execute(_ms_row_statements(table)[0], (ms_id,))
    ]


def replace_locator_suggestions(
    conn: sqlite3.Connection, ms_id: str, rows: Sequence[dict[str, Any]]
) -> None:
    _replace_ms_rows(conn, "locator_suggestions", ms_id, rows)


def locator_suggestions(conn: sqlite3.Connection, ms_id: str) -> list[dict[str, Any]]:
    return _ms_rows(conn, "locator_suggestions", ms_id)


def replace_editorial_invitations(
    conn: sqlite3.Connection, ms_id: str, rows: Sequence[dict[str, Any]]
) -> None:
    _replace_ms_rows(conn, "editorial_invitations", ms_id, rows)


def editorial_invitations(conn: sqlite3.Connection, ms_id: str) -> list[dict[str, Any]]:
    return _ms_rows(conn, "editorial_invitations", ms_id)


def set_editorial_import(conn: sqlite3.Connection, ms_id: str, data: dict[str, Any]) -> None:
    conn.execute(
        "INSERT INTO editorial_imports (ms_id, data_json, imported_at) VALUES (?, ?, ?) "
        "ON CONFLICT(ms_id) DO UPDATE SET data_json = excluded.data_json, "
        "imported_at = excluded.imported_at",
        (ms_id, json.dumps(data, ensure_ascii=False), utcnow()),
    )


def editorial_import(conn: sqlite3.Connection, ms_id: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT data_json FROM editorial_imports WHERE ms_id = ?", (ms_id,)
    ).fetchone()
    return json.loads(row["data_json"]) if row else {}
