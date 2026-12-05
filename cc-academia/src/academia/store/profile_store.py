"""Profiles: institutions, affiliations, education, topics, rank, and the loaded Person.

Everything here is upsert-or-append. A second run over the same topic must enrich
what is already there rather than duplicate it — that is the entire value of
keeping a local database instead of re-querying every time.
"""

from __future__ import annotations

import sqlite3

from academia.core.models import (
    Affiliation,
    Education,
    Institution,
    Person,
    utcnow,
)
from academia.core.text import normalize_title
from academia.store.paper_store import output_by_year
from academia.store.person_store import get_person

#: Profile system -> the identifier column it settles, for a correction someone
#: stated. A system absent here cannot be applied, and the portable layer skips
#: such a fact rather than storing one that changes nothing. It lives with the
#: columns it names: the store knows its own schema, and the portable layer
#: consults it rather than keeping a second copy that can go stale.
PROFILE_COLUMNS = {"scopus": "scopus_id"}


# ---------------------------------------------------- institutions & career


def upsert_institution(conn: sqlite3.Connection, institution: Institution) -> str:
    conn.execute(
        """
        INSERT INTO institutions (inst_id, name, ror_id, country_code, city, type)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(inst_id) DO UPDATE SET
            ror_id       = coalesce(nullif(excluded.ror_id, ''), institutions.ror_id),
            country_code = coalesce(nullif(excluded.country_code, ''), institutions.country_code),
            city         = coalesce(nullif(excluded.city, ''), institutions.city),
            type         = coalesce(nullif(excluded.type, ''), institutions.type)
        """,
        (
            institution.inst_id,
            institution.name,
            institution.ror_id or None,
            institution.country_code or None,
            institution.city or None,
            institution.type or None,
        ),
    )
    return institution.inst_id


def record_affiliation(conn: sqlite3.Connection, person_id: str, aff: Affiliation) -> None:
    """Upsert one affiliation.

    ``year_from`` is part of the primary key and is frequently unknown — a
    correction read off a staff page rarely states a start year. SQLite treats
    every NULL as distinct in a unique index, so ``ON CONFLICT`` cannot see the
    duplicate and each write inserts another row; sharing facts between machines
    turned that into 458k rows for 23 people before it was caught. Undated rows
    are therefore matched explicitly, and only dated ones take the fast path.
    """
    if aff.year_from is None:
        existing = conn.execute(
            "SELECT rowid FROM affiliations "
            "WHERE person_id = ? AND inst_id = ? AND year_from IS NULL",
            (person_id, aff.inst_id),
        ).fetchone()
        if existing is not None:
            conn.execute(
                """
                UPDATE affiliations SET
                    year_to    = coalesce(?, year_to),
                    is_current = max(is_current, ?),
                    department = coalesce(nullif(?, ''), department),
                    role       = coalesce(nullif(?, ''), role),
                    source_url = coalesce(nullif(?, ''), source_url)
                WHERE rowid = ?
                """,
                (
                    aff.year_to,
                    int(aff.is_current),
                    aff.department or "",
                    aff.role or "",
                    aff.source_url or "",
                    existing["rowid"],
                ),
            )
            return

    conn.execute(
        """
        INSERT INTO affiliations (person_id, inst_id, department, role, year_from, year_to,
                                  is_current, source, source_url)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(person_id, inst_id, year_from) DO UPDATE SET
            year_to    = coalesce(excluded.year_to, affiliations.year_to),
            is_current = max(affiliations.is_current, excluded.is_current),
            department = coalesce(nullif(excluded.department, ''), affiliations.department),
            -- OpenAlex has no roles and writes first; ORCID has them and
            -- arrives second, so without this every role was discarded.
            role       = coalesce(nullif(excluded.role, ''), affiliations.role),
            source_url = coalesce(nullif(excluded.source_url, ''), affiliations.source_url)
        """,
        (
            person_id,
            aff.inst_id,
            aff.department or None,
            aff.role or None,
            aff.year_from,
            aff.year_to,
            int(aff.is_current),
            aff.source,
            aff.source_url or None,
        ),
    )


def record_education(conn: sqlite3.Connection, person_id: str, edu: Education) -> None:
    """Education is best-effort: ORCID fills it for roughly 30% of researchers.

    A row without a source URL is not recorded unless it is an explicit editor
    attestation. That provenance is shown as such; it never masquerades as a
    public record.
    """
    if not edu.source_url and edu.source not in {"orcid", "editor_attestation"}:
        return
    conn.execute(
        """
        INSERT INTO education (person_id, inst_id, degree, field, year_from, year_to,
                               advisor_person_id, source, source_url)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(person_id, inst_id, degree) DO UPDATE SET
            field             = coalesce(nullif(excluded.field, ''), education.field),
            year_from         = coalesce(excluded.year_from, education.year_from),
            year_to           = coalesce(excluded.year_to, education.year_to),
            advisor_person_id = coalesce(nullif(excluded.advisor_person_id, ''), education.advisor_person_id),
            source_url        = coalesce(nullif(excluded.source_url, ''), education.source_url)
        """,
        (
            person_id,
            edu.inst_id,
            edu.degree or None,
            edu.field or None,
            edu.year_from,
            edu.year_to,
            edu.advisor_person_id or None,
            edu.source,
            edu.source_url or None,
        ),
    )


def set_person_topics(
    conn: sqlite3.Connection, person_id: str, terms: list[str], *, source: str
) -> None:
    """Replace the topics ``source`` reports for a person.

    Replacement rather than the store's usual append, because topics are a
    snapshot of what a source currently says, not an accumulating record. Left
    additive, a person whose labels change keeps the old ones forever, and the
    topic score — which rewards covering the manuscript's vocabulary — quietly
    inflates on every later run. Other sources' topics are untouched.
    """
    conn.execute(
        "DELETE FROM person_topics WHERE person_id = ? AND source = ?", (person_id, source)
    )
    now = utcnow()
    conn.executemany(
        "INSERT INTO person_topics (person_id, term, source, seen_at) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(person_id, term, source) DO UPDATE SET seen_at = excluded.seen_at",
        [(person_id, term, source, now) for term in terms if term],
    )


def person_topics(conn: sqlite3.Connection, person_id: str) -> list[str]:
    """Distinct topic terms across every source, for scoring."""
    return [
        row["term"]
        for row in conn.execute(
            "SELECT DISTINCT term FROM person_topics WHERE person_id = ? ORDER BY term",
            (person_id,),
        )
    ]


def set_stated_rank(
    conn: sqlite3.Connection, person_id: str, rank: str, *, source_url: str = ""
) -> None:
    """Record a rank read from a page, replacing any earlier reading."""
    conn.execute(
        "INSERT INTO person_ranks (person_id, rank, source_url, seen_at) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(person_id) DO UPDATE SET rank = excluded.rank, "
        "source_url = excluded.source_url, seen_at = excluded.seen_at",
        (person_id, rank, source_url or None, utcnow()),
    )


def record_profile(
    conn: sqlite3.Connection,
    person_id: str,
    profile_id: str,
    *,
    system: str = "scopus",
    source: str = "editor_attestation",
    source_url: str = "",
) -> None:
    """Record a profile someone confirmed, and make it the person's identity.

    Two writes, and both are load-bearing: the provenance row is what travels
    between machines (see ``store.facts``), while the identifier column is what
    every identity lookup reads. Writing only the first would produce a
    correction that is faithfully synced and never applied.
    """
    column = PROFILE_COLUMNS.get(system)
    if column is None or not profile_id:
        raise ValueError(f"cannot record a {system!r} profile id: {profile_id!r}")
    conn.execute(
        """
        INSERT INTO person_profiles
            (person_id, system, profile_id, source, source_url, verified_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(person_id, system) DO UPDATE SET
            profile_id  = excluded.profile_id,
            source      = excluded.source,
            source_url  = coalesce(nullif(excluded.source_url, ''), person_profiles.source_url)
        """,
        (person_id, system, profile_id, source, source_url or None, utcnow()),
    )
    conn.execute(f"UPDATE persons SET {column} = ? WHERE person_id = ?", (profile_id, person_id))  # noqa: S608 -- column is a PROFILE_COLUMNS value; the values are bound as ?


def load_person(conn: sqlite3.Connection, person_id: str) -> Person | None:
    """Rehydrate a full Person, including career history."""
    row = get_person(conn, person_id)
    if row is None:
        return None

    person = Person(
        person_id=row["person_id"],
        display_name=row["display_name"],
        orcid=row["orcid"] or "",
        openalex_id=row["openalex_id"] or "",
        ieee_author_id=row["ieee_author_id"] or "",
        scopus_id=row["scopus_id"] or "",
        s2_id=row["s2_id"] or "",
        confidence=row["confidence"],
        resolution_method=row["resolution_method"],
    )
    person.topics = person_topics(conn, person_id)
    rank_row = conn.execute(
        "SELECT rank, source_url FROM person_ranks WHERE person_id = ?", (person_id,)
    ).fetchone()
    if rank_row is not None:
        person.stated_rank = rank_row["rank"] or ""
        person.rank_source = rank_row["source_url"] or ""
    person.names = [
        r["name_variant"]
        for r in conn.execute(
            "SELECT name_variant FROM person_names WHERE person_id = ?", (person_id,)
        )
    ]
    person.affiliations = [
        Affiliation(
            inst_id=r["inst_id"],
            institution=r["name"] or "",
            country_code=r["country_code"] or "",
            department=r["department"] or "",
            role=r["role"] or "",
            year_from=r["year_from"],
            year_to=r["year_to"],
            is_current=bool(r["is_current"]),
            source=r["source"],
            source_url=r["source_url"] or "",
            kind=r["type"] or "",
        )
        for r in conn.execute(
            """
            SELECT a.*, i.name, i.country_code, i.type FROM affiliations a
            JOIN institutions i ON i.inst_id = a.inst_id
            WHERE a.person_id = ?
            ORDER BY coalesce(a.year_from, 0) DESC
            """,
            (person_id,),
        )
    ]
    person.education = [
        Education(
            inst_id=r["inst_id"],
            institution=r["name"] or "",
            degree=r["degree"] or "",
            field=r["field"] or "",
            year_from=r["year_from"],
            year_to=r["year_to"],
            advisor_person_id=r["advisor_person_id"] or "",
            source=r["source"],
            source_url=r["source_url"] or "",
        )
        for r in conn.execute(
            """
            SELECT e.*, i.name FROM education e
            JOIN institutions i ON i.inst_id = e.inst_id
            WHERE e.person_id = ?
            ORDER BY coalesce(e.year_to, e.year_from, 0)
            """,
            (person_id,),
        )
    ]
    person.works_by_year = output_by_year(conn, person_id)
    return person


def store_institution_for(
    conn: sqlite3.Connection,
    person_id: str,
    *,
    name: str,
    ror_id: str = "",
    country_code: str = "",
    department: str = "",
    role: str = "",
    year_from: int | None = None,
    year_to: int | None = None,
    is_current: bool = False,
    source: str = "openalex",
    source_url: str = "",
    kind: str = "",
) -> str:
    """Convenience wrapper: create the institution then link the person to it."""
    institution = Institution.build(name=name, ror_id=ror_id, country_code=country_code, type=kind)
    upsert_institution(conn, institution)
    record_affiliation(
        conn,
        person_id,
        Affiliation(
            inst_id=institution.inst_id,
            institution=name,
            country_code=country_code,
            department=department,
            role=role,
            year_from=year_from,
            year_to=year_to,
            is_current=is_current,
            source=source,
            source_url=source_url,
        ),
    )
    return institution.inst_id


def normalize_institution_key(name: str) -> str:
    return normalize_title(name)
