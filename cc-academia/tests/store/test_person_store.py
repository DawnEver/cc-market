"""Tests for academia.store.person_store."""

from __future__ import annotations

import pytest

from academia.core.models import Author
from academia.store import person_store


def test_person_resolves_by_orcid_across_name_variants(conn):
    orcid = "0000-0002-1825-0097"
    first = person_store.upsert_person(conn, Author(name="Jian Wang", idx=0, orcid=orcid))
    second = person_store.upsert_person(conn, Author(name="J. Wang", idx=1, orcid=orcid))
    assert first == second
    variants = {r["name_variant"] for r in conn.execute("SELECT name_variant FROM person_names")}
    assert variants == {"Jian Wang", "J. Wang"}


def test_person_resolution_upgrades_when_a_better_identifier_arrives(conn):
    person_id = person_store.upsert_person(conn, Author(name="Jian Wang", idx=0, s2_id="S2-1"))
    assert person_store.get_person(conn, person_id)["resolution_method"] == "s2_id"

    person_store.upsert_person(
        conn, Author(name="Jian Wang", idx=0, s2_id="S2-1", orcid="0000-0002-1825-0097")
    )
    row = person_store.get_person(conn, person_id)
    assert row["resolution_method"] == "orcid"
    assert row["confidence"] == pytest.approx(0.99)


def test_identical_names_without_identifiers_are_not_merged(conn):
    """Name-only matching is banned: a live probe proved it crosses fields."""
    a = person_store.upsert_person(conn, Author(name="Jian Wang", idx=0, openalex_id="A1"))
    b = person_store.upsert_person(conn, Author(name="Jian Wang", idx=0, openalex_id="A2"))
    assert a != b


def test_email_keeps_the_highest_confidence_source(conn):
    person_id = person_store.upsert_person(conn, Author(name="A", idx=0, openalex_id="A1"))
    person_store.record_email(
        conn, person_id, "a@uni.edu.example", source="lab_homepage", confidence=0.6
    )
    person_store.record_email(
        conn, person_id, "a@uni.edu.example", source="published_corresponding", confidence=0.95
    )
    row = person_store.emails_of(conn, person_id)[0]
    assert row["source"] == "published_corresponding"
    assert row["confidence"] == pytest.approx(0.95)
