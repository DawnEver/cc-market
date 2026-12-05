"""Tests for academia.store.profile_store."""

from __future__ import annotations

from academia.core.models import Author
from academia.store import person_store, profile_store


def test_affiliation_and_country_round_trip(conn):
    person_id = person_store.upsert_person(conn, Author(name="A", idx=0, openalex_id="A1"))
    profile_store.store_institution_for(
        conn,
        person_id,
        name="University of Exampleton",
        ror_id="https://ror.org/01ee9ar58",
        country_code="GB",
        year_from=2020,
        is_current=True,
    )
    person = profile_store.load_person(conn, person_id)
    assert person is not None
    assert person.country_code == "GB"
    assert person.current_affiliation.institution == "University of Exampleton"


def test_education_without_a_source_url_is_refused(conn):
    from academia.core.models import Education, Institution

    person_id = person_store.upsert_person(conn, Author(name="A", idx=0, openalex_id="A1"))
    inst = Institution.build(name="Some University")
    profile_store.upsert_institution(conn, inst)

    profile_store.record_education(
        conn,
        person_id,
        Education(inst_id=inst.inst_id, degree="PhD", source="homepage", source_url=""),
    )
    assert conn.execute("SELECT count(*) FROM education").fetchone()[0] == 0

    profile_store.record_education(
        conn,
        person_id,
        Education(inst_id=inst.inst_id, degree="PhD", year_to=2015, source="orcid"),
    )
    assert conn.execute("SELECT count(*) FROM education").fetchone()[0] == 1


def test_editor_attestation_can_record_a_second_degree_at_the_same_institution(conn):
    from academia.core.models import Education, Institution

    person_id = person_store.upsert_person(conn, Author(name="A", idx=0, openalex_id="A1"))
    inst = Institution.build(name="Southeast University")
    profile_store.upsert_institution(conn, inst)
    profile_store.record_education(
        conn, person_id, Education(inst_id=inst.inst_id, degree="Master", source="orcid")
    )
    profile_store.record_education(
        conn,
        person_id,
        Education(inst_id=inst.inst_id, degree="PhD", source="editor_attestation"),
    )

    degrees = conn.execute("SELECT degree, source FROM education ORDER BY degree", ()).fetchall()
    assert [(row["degree"], row["source"]) for row in degrees] == [
        ("Master", "orcid"),
        ("PhD", "editor_attestation"),
    ]


def test_phd_year_and_academic_age(conn):
    from academia.core.models import Education, Institution

    person_id = person_store.upsert_person(conn, Author(name="A", idx=0, openalex_id="A1"))
    inst = Institution.build(name="Some University")
    profile_store.upsert_institution(conn, inst)
    profile_store.record_education(
        conn,
        person_id,
        Education(inst_id=inst.inst_id, degree="Ph.D.", year_to=2015, source="orcid"),
    )
    person = profile_store.load_person(conn, person_id)
    assert person.phd_year == 2015
    assert person.academic_age(2026) == 11


def test_current_employer_prefers_a_university_over_a_funder(conn):
    """OpenAlex marks several institutions current for a prolific author.

    A live run put "Education Department of Fujian Province" in the column an
    editor reads as employer, ahead of the university the person works at.
    """

    person_id = person_store.upsert_person(conn, Author(name="A", idx=0, openalex_id="A1"))
    for name, kind, country in (
        ("Education Department of Fujian Province", "government", "CN"),
        ("Jiangsu University", "education", "CN"),
    ):
        profile_store.store_institution_for(
            conn,
            person_id,
            name=name,
            country_code=country,
            year_from=2020,
            year_to=2026,
            is_current=True,
            kind=kind,
        )

    person = profile_store.load_person(conn, person_id)
    assert person.current_affiliation.institution == "Jiangsu University"


def test_current_employer_falls_back_to_the_most_recent_when_none_is_flagged(conn):

    person_id = person_store.upsert_person(conn, Author(name="A", idx=0, openalex_id="A1"))
    profile_store.store_institution_for(
        conn,
        person_id,
        name="Old University",
        country_code="GB",
        year_from=2005,
        year_to=2010,
        is_current=False,
        kind="education",
    )
    profile_store.store_institution_for(
        conn,
        person_id,
        name="New University",
        country_code="GB",
        year_from=2015,
        year_to=2024,
        is_current=False,
        kind="education",
    )
    person = profile_store.load_person(conn, person_id)
    assert person.current_affiliation.institution == "New University"


def test_between_two_current_universities_the_longer_tenure_wins(conn):
    """The primary employer is the long-running one, not the newest addition."""
    person_id = person_store.upsert_person(conn, Author(name="A", idx=0, openalex_id="A1"))
    profile_store.store_institution_for(
        conn,
        person_id,
        name="Recent Collaboration University",
        country_code="CN",
        year_from=2023,
        year_to=2026,
        is_current=True,
        kind="education",
    )
    profile_store.store_institution_for(
        conn,
        person_id,
        name="Home University",
        country_code="CN",
        year_from=2005,
        year_to=2026,
        is_current=True,
        kind="education",
    )
    person = profile_store.load_person(conn, person_id)
    assert person.current_affiliation.institution == "Home University"


# ------------------------------------------------- relevance term fallback


def test_person_topics_replace_rather_than_accumulate(conn):
    """Re-enriching must not leave last run's topics attached.

    An append-only write means a person whose OpenAlex labels change keeps the
    old ones forever. Because the topic score rewards covering the manuscript's
    vocabulary, accumulated stale terms inflate a candidate's score on every
    later run, with nothing in the report to show why.
    """
    person_id = person_store.upsert_person(
        conn, Author(name="Ada Researcher", idx=0, orcid="0000-0002-1825-0097")
    )
    profile_store.set_person_topics(
        conn, person_id, ["axial flux", "acoustic noise"], source="openalex"
    )
    profile_store.set_person_topics(conn, person_id, ["marine biology"], source="openalex")

    assert profile_store.person_topics(conn, person_id) == ["marine biology"]


def test_person_topics_from_one_source_do_not_clear_another(conn):
    person_id = person_store.upsert_person(
        conn, Author(name="Bo Second", idx=0, orcid="0000-0002-1825-0098")
    )
    profile_store.set_person_topics(conn, person_id, ["axial flux"], source="openalex")
    profile_store.set_person_topics(conn, person_id, ["vibration"], source="orcid")

    assert profile_store.person_topics(conn, person_id) == ["axial flux", "vibration"]


def test_person_topics_survive_a_reload(conn):
    """Topics must outlive the enrich process that fetched them.

    `coi` and `report` run as separate commands and reload every candidate from
    the store. While topics lived only on the in-memory Person, both the topic
    and method score components read empty and scored 0.00 for every candidate
    in a live run — a third of the ranking weight, silently inert.
    """
    person_id = person_store.upsert_person(
        conn, Author(name="Ada Researcher", idx=0, orcid="0000-0002-1825-0097")
    )
    profile_store.set_person_topics(
        conn, person_id, ["axial flux machine", "acoustic noise"], source="openalex"
    )

    reloaded = profile_store.load_person(conn, person_id)
    assert reloaded is not None
    assert reloaded.topics == ["acoustic noise", "axial flux machine"]


# ------------------------------------------------- FTS5 match expression
