"""Tests for academia.store.paper_store."""

from __future__ import annotations

import sqlite3

import pytest

from academia.core.models import Author, Paper, position_label, position_weight
from academia.store import db, paper_store, person_store

from .papers import make_paper


def test_upsert_paper_enriches_instead_of_overwriting(conn):
    rich = make_paper()
    paper_store.upsert_paper(conn, rich)

    thin = make_paper(abstract="", venue="")
    thin.citation_count = 42
    paper_store.upsert_paper(conn, thin)

    row = paper_store.get_paper(conn, rich.paper_id)
    assert row["abstract"] == "A method for suppressing torque ripple."
    assert row["venue"] == "IEEE TIE"
    assert row["citation_count"] == 42


def test_same_doi_in_different_forms_is_one_paper(conn):
    a = make_paper(doi="10.1109/TIE.2024.0001")
    b = make_paper(doi="https://doi.org/10.1109/TIE.2024.0001", source="ieee")
    paper_store.upsert_paper(conn, a)
    paper_store.upsert_paper(conn, b)
    assert conn.execute("SELECT count(*) FROM papers").fetchone()[0] == 1


def test_fulltext_search_finds_by_abstract(conn):
    paper_store.upsert_paper(conn, make_paper())
    hits = paper_store.search_papers(conn, "torque ripple")
    assert len(hits) == 1
    assert hits[0]["title"].startswith("Torque ripple")


def test_authorship_weights_follow_position(conn):
    authors = [
        Author(name="First A", idx=0, position="first", openalex_id="A1"),
        Author(name="Second B", idx=1, position="second", openalex_id="A2"),
        Author(name="Last C", idx=2, position="last", openalex_id="A3"),
    ]
    paper = make_paper(authors=authors)
    _, person_ids = paper_store.ingest_paper(conn, paper)
    weights = {
        r["person_id"]: r["position_weight"]
        for r in conn.execute("SELECT person_id, position_weight FROM authorships")
    }
    assert weights[person_ids[0]] == 1.0
    assert weights[person_ids[1]] == 0.8
    assert weights[person_ids[2]] == 0.8


def test_corresponding_author_outweighs_a_middle_slot():
    assert position_weight("middle", is_corresponding=True) == 1.0
    assert position_weight("middle") == 0.4


@pytest.mark.parametrize(
    "idx,total,expected",
    [
        (0, 5, "first"),
        (1, 5, "second"),
        (4, 5, "last"),
        (2, 5, "middle"),
        (0, 1, "first"),
        (1, 2, "last"),
    ],
)
def test_position_label(idx, total, expected):
    assert position_label(idx, total) == expected


def test_coauthor_edges_accumulate_across_papers(conn):
    a = Author(name="A", idx=0, openalex_id="A1")
    b = Author(name="B", idx=1, openalex_id="A2")
    paper_store.ingest_paper(conn, make_paper(doi="10.1/one", authors=[a, b], year=2020))
    paper_store.ingest_paper(conn, make_paper(doi="10.1/two", authors=[a, b], year=2024))

    edge = conn.execute("SELECT * FROM coauthor_edges").fetchone()
    assert edge["paper_count"] == 2
    assert edge["first_year"] == 2020
    assert edge["last_year"] == 2024


def test_coauthors_can_be_filtered_by_window(conn):
    a = Author(name="A", idx=0, openalex_id="A1")
    b = Author(name="B", idx=1, openalex_id="A2")
    paper_store.ingest_paper(conn, make_paper(doi="10.1/old", authors=[a, b], year=2010))
    person_a = person_store.upsert_person(conn, a)

    assert paper_store.coauthors_of(conn, person_a, since_year=2021) == []
    assert len(paper_store.coauthors_of(conn, person_a)) == 1


def test_relevance_matches_papers_that_share_words_but_not_the_whole_phrase(tmp_path):
    """A coined multi-word topic must not shrink the candidate pool.

    Author keywords arrive as phrases ("temporal-order migration") that appear
    verbatim in one paper on earth — the submission's own. Matching only those
    phrases left a live run scoring 46 of 476 stored papers, which makes every
    later stage arbitrary. Words are matched alongside phrases; BM25 still
    prefers the paper that has them together.
    """
    from academia.referee import discover
    from academia.referee.profile import Profile

    conn = db.connect(tmp_path / "r.db")
    try:
        paper_store.ingest_paper(
            conn,
            Paper(
                paper_id="phrase",
                source="openalex",
                title="Electromagnetic force order analysis",
                abstract="Order decomposition of electromagnetic force in machines.",
                year=2024,
            ),
        )
        paper_store.ingest_paper(
            conn,
            Paper(
                paper_id="words",
                source="openalex",
                title="Acoustic noise of traction machines",
                abstract="Noise measurements, with no force order analysis at all.",
                year=2024,
            ),
        )
        profile = Profile(
            manuscript_id="ms-1",
            title_hash="h",
            journal="tte",
            year=2026,
            primary_topics=["electromagnetic force order", "temporal-order migration"],
        )
        scores = discover.relevance(conn, profile, now_year=2026, limit=50)
        assert set(scores) == {"phrase", "words"}
        assert scores["phrase"] > scores["words"]
    finally:
        conn.close()


def test_match_expression_survives_hostile_topic_text(tmp_path):
    """Topic text comes from the submission's own keyword line.

    An unbalanced double quote makes an unterminated FTS5 phrase; _bm25_scores
    catches the OperationalError and returns nothing, so a malformed keyword
    silently empties the candidate pool. A crafted one could instead widen the
    match to every stored paper and let a submitting author steer which
    reviewers surface. The expression must stay valid and stay scoped whatever
    the keyword line contains.
    """
    from academia.referee.discover import _match_expression

    conn = db.connect(tmp_path / "hostile.db")
    try:
        paper_store.ingest_paper(
            conn,
            Paper(paper_id="p1", source="openalex", title="Axial flux machines", year=2024),
        )
        paper_store.ingest_paper(
            conn,
            Paper(paper_id="p2", source="openalex", title="Unrelated marine biology", year=2024),
        )
        expression = _match_expression(['3" pipe" OR machine OR "', "axial flux"])
        assert '"' not in expression.replace('""', "").strip('"').replace('" OR "', "")
        # Executes, and does not turn into a match-everything expression.
        found = {row["paper_id"] for row in paper_store.search_papers(conn, expression, limit=10)}
        assert found == {"p1"}
    finally:
        conn.close()


def test_bm25_reports_a_broken_expression_rather_than_returning_nothing(tmp_path, caplog):
    """A silently empty pool reads to an editor as 'no reviewers exist'."""

    conn = db.connect(tmp_path / "b.db")
    try:
        paper_store.ingest_paper(
            conn,
            Paper(paper_id="p1", source="openalex", title="Axial flux machines", year=2024),
        )
        with pytest.raises(sqlite3.OperationalError):
            paper_store.search_papers(conn, 'unbalanced "', limit=10)
    finally:
        conn.close()
