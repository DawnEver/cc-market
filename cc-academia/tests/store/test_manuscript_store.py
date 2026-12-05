"""Tests for academia.store.manuscript_store."""

from __future__ import annotations

import pytest

from academia.core.models import Author
from academia.store import manuscript_store, person_store


def test_run_artifacts_are_scoped_to_a_run(conn):
    person_id = person_store.upsert_person(conn, Author(name="A", idx=0, openalex_id="A1"))
    manuscript_store.create_manuscript(
        conn, ms_id="ms1", journal="TIE", title_hash="abc", origin_countries=["CN"]
    )
    manuscript_store.create_run(conn, run_id="run1", ms_id="ms1")
    manuscript_store.record_score(conn, "run1", person_id, 0.87, {"topic": 0.9})
    manuscript_store.record_coi(
        conn, "run1", person_id, rule="recent_coauthor", status="BLOCK", evidence={"year": 2024}
    )

    verdicts = manuscript_store.coi_for(conn, "run1", person_id)
    assert len(verdicts) == 1 and verdicts[0]["status"] == "BLOCK"


def test_manuscript_stores_no_title_text(conn):
    """Confidentiality: only a hash and the origin countries are persisted."""
    manuscript_store.create_manuscript(
        conn, ms_id="ms1", journal="TIE", title_hash="deadbeef", origin_countries=["CN"]
    )
    row = conn.execute("SELECT * FROM manuscripts").fetchone()
    assert set(row.keys()) == {"ms_id", "journal", "title_hash", "origin_countries", "created_at"}
    assert row["title_hash"] == "deadbeef"


def test_invitation_history_survives_across_manuscripts(conn):
    person_id = person_store.upsert_person(conn, Author(name="A", idx=0, openalex_id="A1"))
    manuscript_store.record_invitation(conn, person_id, "ms1", responded=False)
    manuscript_store.record_invitation(conn, person_id, "ms2", responded=True, accepted=True)
    history = manuscript_store.invitation_history(conn, person_id)
    assert len(history) == 2


def test_manuscript_rows_refuse_an_undeclared_table(conn):
    """Table names are a closed set of literal statements, never interpolated SQL."""
    from academia.store import manuscript_store

    with pytest.raises(ValueError, match="no manuscript-row table"):
        manuscript_store._replace_ms_rows(conn, "people; DROP TABLE people", "ms-1", [])


def test_manuscript_rows_read_refuses_an_undeclared_table(conn):
    from academia.store import manuscript_store

    with pytest.raises(ValueError, match="no manuscript-row table"):
        manuscript_store._ms_rows(conn, "people", "ms-1")
