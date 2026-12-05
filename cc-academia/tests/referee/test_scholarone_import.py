"""Tests for academia.referee.scholarone_import: storing a parsed Assign Reviewers page."""

from __future__ import annotations

import pytest

from academia.referee import scholarone_import


@pytest.fixture()
def conn(tmp_path):
    from academia.store import db

    with db.session(tmp_path / "store.db") as connection:
        yield connection


def _harvested(conn, name, **ids):
    from academia.core.models import Author
    from academia.store import person_store

    return person_store.upsert_person(conn, Author(name=name, idx=0, **ids))


def test_import_matches_by_orcid_then_email_then_name(conn, page):
    from academia.store import manuscript_store, person_store

    erin = _harvested(conn, "E. Imaginary", orcid="0000-0000-0000-0001")
    frank = _harvested(conn, "Frank M.", openalex_id="A-frank")
    person_store.record_email(conn, frank, "f.madeup@example.org", source="orcid_public")
    chen = _harvested(conn, "Chen Placeholder", openalex_id="A-chen")
    rows = [{"person_id": pid} for pid in (erin, frank, chen)]

    result = scholarone_import.store_page(conn, page, "ms-1", candidate_rows=rows)

    methods = {
        row["person_id"]: row["match_method"]
        for row in manuscript_store.locator_suggestions(conn, "ms-1")
    }
    assert methods == {erin: "orcid", frank: "email", chen: "name"}
    assert result.locator == {"orcid": 1, "email": 1, "name": 1}

    invited = {
        row["person_id"]: row for row in manuscript_store.editorial_invitations(conn, "ms-1")
    }
    assert chen in invited and invited[chen]["match_method"] == "name"
    assert len(invited) == 4
    history = {r["person_id"]: r for r in conn.execute("SELECT * FROM review_history")}
    assert (history[chen]["responded"], history[chen]["accepted"]) == (1, 1)
    assert all(r["ms_id"] == "ms-1" for r in history.values())


def test_a_name_never_matches_outside_this_runs_candidates(conn, page):
    from academia.store import manuscript_store

    stranger = _harvested(conn, "Frank Madeup", openalex_id="A-other-frank")
    scholarone_import.store_page(conn, page, "ms-1", candidate_rows=[])
    frank = next(
        r
        for r in manuscript_store.locator_suggestions(conn, "ms-1")
        if r["data"]["name"] == "Frank Madeup"
    )
    assert frank["person_id"] != stranger
    assert frank["match_method"] == "new"


def test_locator_people_join_the_candidate_pool_without_evidence(conn, page):
    ours = _harvested(conn, "E. Imaginary", orcid="0000-0000-0000-0001")
    rows = [{"person_id": ours, "evidence": [{"paper_id": "p"}], "relevant_papers": []}]
    scholarone_import.store_page(conn, page, "ms-1", candidate_rows=rows)

    merged = scholarone_import.merge_candidates(conn, rows, "ms-1")
    assert merged[0] is rows[0]
    added = merged[1:]
    assert len(added) == 2
    assert all(row["evidence"] == [] and row["relevant_papers"] == [] for row in added)
    assert not any(row["harvested"] for row in added)
    # Merging twice adds nobody twice.
    assert scholarone_import.merge_candidates(conn, merged, "ms-1") == merged


def test_import_is_idempotent(conn, page):
    from academia.store import manuscript_store

    scholarone_import.store_page(conn, page, "ms-1", candidate_rows=[])
    scholarone_import.store_page(conn, page, "ms-1", candidate_rows=[])
    assert len(manuscript_store.locator_suggestions(conn, "ms-1")) == 3
    assert conn.execute("SELECT count(*) FROM review_history").fetchone()[0] == 4
    summary = manuscript_store.editorial_import(conn, "ms-1")
    assert summary["summary"]["invited"] == 4
    assert summary["locator_total"] == 7
