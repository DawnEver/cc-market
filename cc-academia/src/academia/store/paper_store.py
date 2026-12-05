"""Papers and authorships: works, who wrote them, and what the store derives from that.

Everything here is upsert-or-append. A second run over the same topic must enrich
what is already there rather than duplicate it — that is the entire value of
keeping a local database instead of re-querying every time.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence

from academia.core.models import (
    Paper,
)
from academia.store.person_store import upsert_person

# --------------------------------------------------------------------- papers


def upsert_paper(conn: sqlite3.Connection, paper: Paper) -> str:
    """Insert or enrich a paper. Existing non-empty fields are never blanked."""
    row = paper.to_row()
    conn.execute(
        """
        INSERT INTO papers (paper_id, doi, title, abstract, year, venue, venue_type,
                            citation_count, source, source_id, url, pdf_url,
                            landing_page_url, first_seen, last_seen)
        VALUES (:paper_id, :doi, :title, :abstract, :year, :venue, :venue_type,
                :citation_count, :source, :source_id, :url, :pdf_url,
                :landing_page_url, :first_seen, :last_seen)
        ON CONFLICT(paper_id) DO UPDATE SET
            doi            = coalesce(nullif(excluded.doi, ''), papers.doi),
            abstract       = coalesce(nullif(excluded.abstract, ''), papers.abstract),
            year           = coalesce(excluded.year, papers.year),
            venue          = coalesce(nullif(excluded.venue, ''), papers.venue),
            venue_type     = coalesce(nullif(excluded.venue_type, ''), papers.venue_type),
            citation_count = coalesce(excluded.citation_count, papers.citation_count),
            url            = coalesce(nullif(excluded.url, ''), papers.url),
            pdf_url        = coalesce(nullif(excluded.pdf_url, ''), papers.pdf_url),
            landing_page_url = coalesce(nullif(excluded.landing_page_url, ''),
                                        papers.landing_page_url),
            last_seen      = excluded.last_seen
        """,
        row,
    )

    if paper.terms:
        conn.executemany(
            """
            INSERT INTO paper_terms (paper_id, term, kind, score)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(paper_id, term, kind) DO UPDATE SET score = coalesce(excluded.score, paper_terms.score)
            """,
            [(paper.paper_id, term, kind, score) for term, kind, score in paper.terms],
        )

    if paper.referenced_ids:
        conn.executemany(
            "INSERT OR IGNORE INTO paper_refs (paper_id, referenced_paper_id) VALUES (?, ?)",
            [(paper.paper_id, ref) for ref in paper.referenced_ids],
        )

    return paper.paper_id


def search_papers(conn: sqlite3.Connection, query: str, limit: int = 50) -> list[sqlite3.Row]:
    """BM25-ranked full-text search. FTS5 returns lower scores for better matches."""
    return conn.execute(
        """
        SELECT p.*, bm25(papers_fts) AS bm25_score
        FROM papers_fts
        JOIN papers p ON p.rowid = papers_fts.rowid
        WHERE papers_fts MATCH ?
        ORDER BY bm25_score
        LIMIT ?
        """,
        (query, limit),
    ).fetchall()


def get_paper(conn: sqlite3.Connection, paper_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM papers WHERE paper_id = ?", (paper_id,)).fetchone()


# --------------------------------------------------------------- authorships


def record_authorships(conn: sqlite3.Connection, paper: Paper) -> list[str]:
    """Attach every author of a paper, returning their person ids in order."""
    person_ids: list[str] = []
    total = len(paper.authors)
    for author in paper.authors:
        person_id = upsert_person(conn, author)
        person_ids.append(person_id)
        conn.execute(
            """
            INSERT INTO authorships (paper_id, person_id, idx, position, is_corresponding, position_weight)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(paper_id, person_id) DO UPDATE SET
                idx              = excluded.idx,
                position         = excluded.position,
                is_corresponding = max(authorships.is_corresponding, excluded.is_corresponding),
                position_weight  = max(authorships.position_weight, excluded.position_weight)
            """,
            (
                paper.paper_id,
                person_id,
                author.idx,
                author.position,
                int(author.is_corresponding),
                author.weight,
            ),
        )
    _update_coauthor_edges(conn, person_ids, paper.year)
    del total
    return person_ids


def _update_coauthor_edges(
    conn: sqlite3.Connection, person_ids: Sequence[str], year: int | None
) -> None:
    """Maintain an undirected co-authorship graph, stored once per unordered pair."""
    unique = sorted(set(person_ids))
    for i, a in enumerate(unique):
        for b in unique[i + 1 :]:
            conn.execute(
                """
                INSERT INTO coauthor_edges (a_person_id, b_person_id, paper_count, first_year, last_year)
                VALUES (?, ?, 1, ?, ?)
                ON CONFLICT(a_person_id, b_person_id) DO UPDATE SET
                    paper_count = coauthor_edges.paper_count + 1,
                    first_year  = min(coalesce(coauthor_edges.first_year, excluded.first_year), coalesce(excluded.first_year, coauthor_edges.first_year)),
                    last_year   = max(coalesce(coauthor_edges.last_year, excluded.last_year), coalesce(excluded.last_year, coauthor_edges.last_year))
                """,
                (a, b, year, year),
            )


def coauthors_of(
    conn: sqlite3.Connection, person_id: str, since_year: int | None = None
) -> list[sqlite3.Row]:
    rows = conn.execute(
        """
        SELECT b_person_id AS other, paper_count, first_year, last_year
        FROM coauthor_edges WHERE a_person_id = ?
        UNION ALL
        SELECT a_person_id AS other, paper_count, first_year, last_year
        FROM coauthor_edges WHERE b_person_id = ?
        """,
        (person_id, person_id),
    ).fetchall()
    if since_year is None:
        return rows
    return [r for r in rows if (r["last_year"] or 0) >= since_year]


def papers_of(conn: sqlite3.Connection, person_id: str, limit: int = 50) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT p.*, a.idx, a.position, a.position_weight
        FROM authorships a JOIN papers p ON p.paper_id = a.paper_id
        WHERE a.person_id = ?
        ORDER BY coalesce(p.year, 0) DESC
        LIMIT ?
        """,
        (person_id, limit),
    ).fetchall()


def authors_of_paper(conn: sqlite3.Connection, paper_id: str) -> list[sqlite3.Row]:
    """The paper's author slots in order: person_id, display_name, position, weight."""
    return conn.execute(
        """
        SELECT a.person_id, pe.display_name, a.position, a.position_weight
        FROM authorships a LEFT JOIN persons pe ON pe.person_id = a.person_id
        WHERE a.paper_id = ?
        ORDER BY a.idx
        """,
        (paper_id,),
    ).fetchall()


def paper_terms(conn: sqlite3.Connection, paper_id: str) -> list[str]:
    """The index terms stored for a paper."""
    return [
        row["term"]
        for row in conn.execute("SELECT term FROM paper_terms WHERE paper_id = ?", (paper_id,))
    ]


def papers_with_pages(conn: sqlite3.Connection, person_id: str) -> list[sqlite3.Row]:
    """A person's papers with a landing page or PDF URL, corresponding-author ones first.

    ``corresponding_count`` is how many authors of the paper are corresponding.
    """
    return conn.execute(
        """
        SELECT p.paper_id, p.landing_page_url, p.pdf_url, a.is_corresponding,
               (SELECT count(*) FROM authorships peers
                WHERE peers.paper_id = p.paper_id AND peers.is_corresponding = 1)
               AS corresponding_count
        FROM authorships a
        JOIN papers p ON p.paper_id = a.paper_id
        WHERE a.person_id = ?
          AND (
                (p.landing_page_url IS NOT NULL AND p.landing_page_url <> '')
             OR (p.pdf_url IS NOT NULL AND p.pdf_url <> '')
          )
        ORDER BY a.is_corresponding DESC, p.year DESC
        """,
        (person_id,),
    ).fetchall()


def dois_of_people(conn: sqlite3.Connection, person_ids: Sequence[str]) -> list[str]:
    """Distinct lower-cased DOIs of the papers these people authored."""
    if not person_ids:
        return []
    placeholders = ",".join("?" for _ in person_ids)
    rows = conn.execute(
        f"""
        SELECT DISTINCT lower(p.doi) AS doi
        FROM papers p
        JOIN authorships a ON a.paper_id = p.paper_id
        WHERE a.person_id IN ({placeholders})
          AND p.doi <> ''
        """,  # noqa: S608 -- only ? placeholders are interpolated; person_ids are bound
        list(person_ids),
    ).fetchall()
    return [row["doi"] for row in rows]


def set_pdf_url_for_doi(conn: sqlite3.Connection, doi: str, url: str) -> int:
    """Point every paper with this DOI at *url*; returns how many rows changed."""
    cursor = conn.execute(
        "UPDATE papers SET pdf_url = ? WHERE lower(doi) = ? AND coalesce(pdf_url, '') <> ?",
        (url, doi.lower(), url),
    )
    return cursor.rowcount


def record_output(
    conn: sqlite3.Connection,
    person_id: str,
    works_by_year: dict[int, int],
    *,
    source: str,
    source_url: str = "",
) -> None:
    """Store a person's yearly output as their bibliographic profile reports it."""
    for year, works in works_by_year.items():
        conn.execute(
            """
            INSERT INTO person_output (person_id, year, works, source, source_url)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(person_id, year, source) DO UPDATE SET
                works      = excluded.works,
                source_url = coalesce(nullif(excluded.source_url, ''), person_output.source_url)
            """,
            (person_id, int(year), int(works), source, source_url or None),
        )


def output_by_year(conn: sqlite3.Connection, person_id: str) -> dict[int, int]:
    """Works per year across every source that reported any, newest wins ties."""
    rows = conn.execute(
        "SELECT year, max(works) AS works FROM person_output WHERE person_id = ? GROUP BY year",
        (person_id,),
    ).fetchall()
    return {int(row["year"]): int(row["works"]) for row in rows}


def publication_years(conn: sqlite3.Connection, person_id: str) -> list[int]:
    """The year of each paper this person authored, newest first.

    One entry per paper, not per distinct year: an activity rule counting
    publications would otherwise read three papers in one year as one.

    Career length and recent activity are both read from here rather than from
    a career record: ORCID states an employment history for a minority of
    researchers, while the publication record is the evidence the pool was
    built from in the first place.
    """
    rows = conn.execute(
        """
        SELECT p.year
        FROM authorships a JOIN papers p ON p.paper_id = a.paper_id
        WHERE a.person_id = ? AND p.year IS NOT NULL
        ORDER BY p.year DESC
        """,
        (person_id,),
    ).fetchall()
    return [int(row["year"]) for row in rows]


def ingest_paper(conn: sqlite3.Connection, paper: Paper) -> tuple[str, list[str]]:
    """Store a paper together with its people. The one call the pipelines use."""
    upsert_paper(conn, paper)
    person_ids = record_authorships(conn, paper)
    return paper.paper_id, person_ids
