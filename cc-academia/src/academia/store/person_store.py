"""People: identity resolution, name variants, identifier lookups and emails.

Everything here is upsert-or-append. A second run over the same topic must enrich
what is already there rather than duplicate it — that is the entire value of
keeping a local database instead of re-querying every time.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable

from academia.core.models import (
    Author,
    stable_id,
    utcnow,
)
from academia.core.text import normalize_name, normalize_orcid

# -------------------------------------------------------------------- people


def _find_person_id(conn: sqlite3.Connection, author: Author) -> str | None:
    """Identity lookup in strict precedence order.

    ORCID first (89% coverage in the target domain), then persistent source ids.
    Name matching is never used here — a live probe for a common name returned a
    researcher from an unrelated field.

    A Scopus author id counts as a persistent id like the others. It is not
    always *reached* by one: a bibliometric match may propose it from a name,
    but the proposal is admitted only on corroborating evidence, and what gets
    stored and looked up here is the id.
    """
    for column, value in (
        ("orcid", normalize_orcid(author.orcid)),
        ("openalex_id", author.openalex_id),
        ("ieee_author_id", author.ieee_author_id),
        ("scopus_id", author.scopus_id),
        ("s2_id", author.s2_id),
    ):
        if not value:
            continue
        row = conn.execute(
            f"SELECT person_id FROM persons WHERE {column} = ?",  # noqa: S608 -- column is one of the literal identifier columns above; the value is bound as ?
            (value,),
        ).fetchone()
        if row:
            return row["person_id"]
    return None


def _resolution_for(author: Author) -> tuple[str, float]:
    """The confidence ladder. An identifier is an identity; a name never is.

    ``scopus_id`` scores what ``ieee_author_id`` scores: both are persistent
    source ids of the same kind, and Scopus has the extra property that its
    id is only recorded once corroborating evidence supported it, so it is if
    anything the better established of the two. Neither outranks an ORCID,
    which the person controls and which no matching can get wrong.
    """
    if normalize_orcid(author.orcid):
        return "orcid", 0.99
    if author.openalex_id:
        return "openalex_id", 0.9
    if author.ieee_author_id:
        return "ieee_author_id", 0.85
    if author.scopus_id:
        return "scopus_id", 0.85
    if author.s2_id:
        return "s2_id", 0.8
    return "name_only", 0.3


def upsert_person(conn: sqlite3.Connection, author: Author) -> str:
    """Resolve an author slot to a person row, creating it when new."""
    person_id = _find_person_id(conn, author)
    method, confidence = _resolution_for(author)
    now = utcnow()

    if person_id is None:
        seed = (
            normalize_orcid(author.orcid)
            or author.openalex_id
            or author.ieee_author_id
            or author.scopus_id
            or author.s2_id
            or f"name:{author.name_key}"
        )
        person_id = stable_id("person", seed)
        conn.execute(
            """
            INSERT INTO persons (person_id, display_name, orcid, openalex_id, ieee_author_id,
                                 scopus_id, s2_id, confidence, resolution_method,
                                 first_seen, last_seen)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(person_id) DO UPDATE SET last_seen = excluded.last_seen
            """,
            (
                person_id,
                author.name,
                normalize_orcid(author.orcid) or None,
                author.openalex_id or None,
                author.ieee_author_id or None,
                author.scopus_id or None,
                author.s2_id or None,
                confidence,
                method,
                now,
                now,
            ),
        )
    else:
        # Merge newly-learned identifiers; a better identifier upgrades confidence.
        conn.execute(
            """
            UPDATE persons SET
                orcid             = coalesce(nullif(?, ''), orcid),
                openalex_id       = coalesce(nullif(?, ''), openalex_id),
                ieee_author_id    = coalesce(nullif(?, ''), ieee_author_id),
                scopus_id         = coalesce(nullif(?, ''), scopus_id),
                s2_id             = coalesce(nullif(?, ''), s2_id),
                confidence        = max(confidence, ?),
                resolution_method = CASE WHEN ? > confidence THEN ? ELSE resolution_method END,
                last_seen         = ?
            WHERE person_id = ?
            """,
            (
                normalize_orcid(author.orcid),
                author.openalex_id,
                author.ieee_author_id,
                author.scopus_id,
                author.s2_id,
                confidence,
                confidence,
                method,
                now,
                person_id,
            ),
        )

    conn.execute(
        "INSERT OR IGNORE INTO person_names (person_id, name_variant) VALUES (?, ?)",
        (person_id, author.name),
    )
    return person_id


def add_name_variants(conn: sqlite3.Connection, person_id: str, variants: Iterable[str]) -> None:
    conn.executemany(
        "INSERT OR IGNORE INTO person_names (person_id, name_variant) VALUES (?, ?)",
        [(person_id, v) for v in variants if v],
    )


def get_person(conn: sqlite3.Connection, person_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM persons WHERE person_id = ?", (person_id,)).fetchone()


def find_person_by_name(conn: sqlite3.Connection, name: str) -> list[sqlite3.Row]:
    """Name lookup, for COI exclusion only — never for recommendation."""
    key = normalize_name(name)
    rows = conn.execute(
        """
        SELECT DISTINCT p.* FROM persons p
        JOIN person_names n ON n.person_id = p.person_id
        """
    ).fetchall()
    return [
        r
        for r in rows
        if normalize_name(r["display_name"]) == key or _matches_variant(conn, r["person_id"], key)
    ]


def _matches_variant(conn: sqlite3.Connection, person_id: str, key: str) -> bool:
    variants = conn.execute(
        "SELECT name_variant FROM person_names WHERE person_id = ?", (person_id,)
    ).fetchall()
    return any(normalize_name(v["name_variant"]) == key for v in variants)


# ------------------------------------------------------------------- emails


def record_email(
    conn: sqlite3.Connection,
    person_id: str,
    email: str,
    *,
    source: str,
    source_url: str = "",
    confidence: float = 0.0,
) -> None:
    """Only ever called with an address that was actually observed somewhere public."""
    conn.execute(
        """
        INSERT INTO emails (person_id, email, source, source_url, confidence, verified_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(person_id, email) DO UPDATE SET
            confidence  = max(emails.confidence, excluded.confidence),
            source      = CASE WHEN excluded.confidence > emails.confidence THEN excluded.source ELSE emails.source END,
            source_url  = coalesce(nullif(excluded.source_url, ''), emails.source_url),
            verified_at = excluded.verified_at
        """,
        (person_id, email.lower(), source, source_url or None, confidence, utcnow()),
    )


def emails_of(conn: sqlite3.Connection, person_id: str) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM emails WHERE person_id = ? ORDER BY confidence DESC", (person_id,)
    ).fetchall()


def person_by_email(conn: sqlite3.Connection, email: str) -> str | None:
    row = conn.execute(
        "SELECT person_id FROM emails WHERE email = ?", ((email or "").lower(),)
    ).fetchone()
    return row["person_id"] if row else None


def person_by_orcid(conn: sqlite3.Connection, orcid: str) -> str | None:
    clean = normalize_orcid(orcid)
    if not clean:
        return None
    row = conn.execute("SELECT person_id FROM persons WHERE orcid = ?", (clean,)).fetchone()
    return row["person_id"] if row else None


def person_by_openalex_id(conn: sqlite3.Connection, openalex_id: str) -> str | None:
    row = conn.execute(
        "SELECT person_id FROM persons WHERE openalex_id = ?", (openalex_id,)
    ).fetchone()
    return row["person_id"] if row else None


def set_openalex_id(conn: sqlite3.Connection, person_id: str, openalex_id: str) -> None:
    conn.execute("UPDATE persons SET openalex_id = ? WHERE person_id = ?", (openalex_id, person_id))


def set_resolution(
    conn: sqlite3.Connection, person_id: str, method: str, confidence: float
) -> None:
    """Record how a person's identity was resolved and how sure that is."""
    conn.execute(
        "UPDATE persons SET resolution_method = ?, confidence = ? WHERE person_id = ?",
        (method, confidence, person_id),
    )


def adopt_orcid(conn: sqlite3.Connection, person_id: str, orcid: str) -> None:
    """Give a person without an ORCID this one: an identifier, so confidence 0.99."""
    conn.execute(
        "UPDATE persons SET orcid = ?, confidence = max(confidence, 0.99), "
        "resolution_method = 'orcid' WHERE person_id = ? AND coalesce(orcid, '') = ''",
        (orcid, person_id),
    )
