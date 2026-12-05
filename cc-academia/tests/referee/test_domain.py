"""Referee domain logic lives in referee/ and documents/, not in the CLI: the CLI parses arguments and
prints; these functions decide."""

from __future__ import annotations

import pytest

from academia.core.errors import UsageError
from academia.documents.manuscript import parse_author_spec
from academia.referee import emails as email_module
from academia.referee import enrich, rank
from academia.referee.profile import Query, queries_fingerprint, require_approved_queries


def test_parse_author_spec_reads_name_institution_country():
    authors = parse_author_spec("Ada Lovelace|Univ X|gb; Alan Turing; ")
    assert [(a.name, a.affiliation, a.country) for a in authors] == [
        ("Ada Lovelace", "Univ X", "GB"),
        ("Alan Turing", "", ""),
    ]
    assert parse_author_spec(None) == []


def test_merge_person_rows_replaces_only_the_people_updated():
    existing = [{"person_id": "a", "v": 1}, {"person_id": "b", "v": 2}]
    assert enrich.merge_person_rows(existing, [{"person_id": "a", "v": 3}]) == [
        {"person_id": "a", "v": 3},
        {"person_id": "b", "v": 2},
    ]


def test_evidence_from_dict_round_trips_optional_fields():
    e = rank.Evidence.from_dict(
        {
            "paper_id": "p",
            "title": "T",
            "year": 2020,
            "position": "first",
            "position_weight": 1.0,
            "similarity": 0.5,
            "doi": "10.1/x",
        }
    )
    assert (e.paper_id, e.doi, e.url, e.venue) == ("p", "10.1/x", "", "")


class _State:
    def __init__(self, approved: str) -> None:
        self.approved_queries = approved


class _Profile:
    def __init__(self) -> None:
        self.queries = [Query(query_id="q1", expression="motor windings")]


def test_require_approved_queries_gates_on_the_fingerprint():
    profile = _Profile()
    with pytest.raises(UsageError, match="not been reviewed"):
        require_approved_queries("s", _State(""), profile)
    with pytest.raises(UsageError, match="changed since"):
        require_approved_queries("s", _State("stale"), profile)
    require_approved_queries("s", _State(queries_fingerprint(profile.queries)), profile)


def test_verdict_from_dict_replays_the_audited_findings():
    from academia.referee import coi

    row = {
        "person_id": "p",
        "findings": [
            {"rule": "coauthor", "status": coi.BLOCK, "evidence": {"paper": "x"}},
        ],
    }
    verdict = coi.Verdict.from_dict(row)
    assert verdict.person_id == "p" and verdict.blocked
    assert verdict.findings[0].rule == "coauthor"


def test_report_emails_prefer_audit_then_store_and_list_an_alternate(tmp_path):
    from academia.core.models import Author
    from academia.store import db, person_store

    conn = db.connect(tmp_path / "r.db")
    try:
        a = person_store.upsert_person(
            conn, Author(name="Ann Example", idx=0, orcid="0000-0001-0000-0001")
        )
        b = person_store.upsert_person(
            conn, Author(name="Bo Example", idx=0, orcid="0000-0001-0000-0002")
        )
        person_store.record_email(conn, b, "bo@uni.example", source="orcid", confidence=0.9)
        person_store.record_email(conn, b, "bo2@uni.example", source="page", confidence=0.5)
        audit = {a: {"email": {"email": "ann@uni.example", "source": "orcid", "confidence": 0.8}}}
        emails, alternates = email_module.report_emails(conn, [a, b], audit)
        assert emails[a].email == "ann@uni.example"
        assert emails[b].email == "bo@uni.example"
        assert alternates[b].email == "bo2@uni.example" and a not in alternates
    finally:
        conn.close()
