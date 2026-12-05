"""Fill in a candidate's affiliation, career history and reviewing record.

Background and email are one step rather than two on purpose. ORCID fills the
education section for roughly 30% of researchers in this field (measured on a
live sample), so an institutional homepage often has to be fetched anyway — and
that single fetch can yield both the address and the degree history, with one
shared ``source_url`` backing both claims. The address side lives in
``academia.referee.emails`` and ``academia.referee.email_discovery``.
"""

from __future__ import annotations

import sqlite3

from academia.core import log
from academia.core.errors import SourceError
from academia.core.models import Education, Institution, Person
from academia.sources.openalex import OpenAlex
from academia.sources.orcid import Contact, Orcid
from academia.store import manuscript_store, paper_store, person_store, profile_store


def enrich_from_openalex(
    conn: sqlite3.Connection, person: Person, *, source: OpenAlex | None = None
) -> Person:
    """Affiliations, countries and topic profile — the fields IEEE never returns."""
    if not person.openalex_id:
        return person
    client = source or OpenAlex()
    try:
        profile = client.get_author(person.openalex_id)
    except SourceError as error:
        log.warn(f"openalex enrichment failed for {person.display_name}: {error}")
        return person
    if profile is None:
        return person

    for affiliation in profile.affiliations:
        profile_store.store_institution_for(
            conn,
            person.person_id,
            name=affiliation.institution,
            country_code=affiliation.country_code,
            year_from=affiliation.year_from,
            year_to=affiliation.year_to,
            is_current=affiliation.is_current,
            kind=affiliation.kind,
            source="openalex",
            source_url=affiliation.source_url,
        )
    if profile.names:
        person_store.add_name_variants(conn, person.person_id, profile.names)
    if profile.orcid and not person.orcid:
        person_store.adopt_orcid(conn, person.person_id, profile.orcid)
    if profile.topics:
        profile_store.set_person_topics(conn, person.person_id, profile.topics, source="openalex")
    if profile.works_by_year:
        paper_store.record_output(
            conn,
            person.person_id,
            profile.works_by_year,
            source="openalex",
            source_url=f"https://openalex.org/{profile.openalex_id}" if profile.openalex_id else "",
        )
        person.works_by_year = profile.works_by_year
    person.topics = profile.topics or person.topics
    return person


def enrich_from_orcid(
    conn: sqlite3.Connection, person: Person, *, source: Orcid | None = None
) -> Person:
    """Education and employment. Absent for most records, and that is acceptable."""
    if not person.orcid:
        return person
    client = source or Orcid()
    try:
        record = client.get_author(person.orcid)
    except SourceError as error:
        log.warn(f"orcid enrichment failed for {person.display_name}: {error}")
        return person
    if record is None:
        return person

    for education in record.education:
        from academia.core.models import Institution

        institution = Institution.build(name=education.institution, country_code="")
        profile_store.upsert_institution(conn, institution)
        education.inst_id = institution.inst_id
        profile_store.record_education(conn, person.person_id, education)

    for employment in record.affiliations:
        profile_store.store_institution_for(
            conn,
            person.person_id,
            name=employment.institution,
            country_code=employment.country_code,
            department=employment.department,
            role=employment.role,
            year_from=employment.year_from,
            year_to=employment.year_to,
            is_current=employment.is_current,
            source="orcid",
            source_url=employment.source_url,
        )
    return person


_JOURNAL_NAMES: dict[str, str] = {}


def _journal_name(issn: str) -> str:
    """ISSN to title via OpenAlex, once per process; empty when unresolved."""
    if issn not in _JOURNAL_NAMES:
        from academia.sources.openalex import journal_name

        try:
            _JOURNAL_NAMES[issn] = journal_name(issn)
        except SourceError as error:
            log.warn(f"journal name for ISSN {issn} not resolved: {error}")
            return ""
    return _JOURNAL_NAMES[issn]


def enrich_reviews(conn: sqlite3.Connection, person: Person, *, source=None) -> Person:
    """The public reviewing record, from the ORCID peer-review section.

    Nothing is stored when there is no ORCID or the record cannot be read, so
    the report says "unknown" rather than "0". A record that is read and lists
    nothing is stored as checked-and-empty: no *public* review, which is still
    not evidence that the person never reviewed.
    """
    if not person.orcid:
        return person
    client = source or Orcid()
    try:
        reviews = client.get_peer_reviews(person.orcid)
    except SourceError as error:
        log.warn(f"orcid peer reviews failed for {person.display_name}: {error}")
        return person
    if reviews is None:
        return person
    manuscript_store.set_review_record(
        conn,
        person.person_id,
        [
            {
                "review_key": review.put_code or f"{review.group_id}:{index}",
                "group_id": review.group_id,
                "journal": (_journal_name(review.issn) if review.issn else "") or review.group_id,
                "completed": review.completed,
            }
            for index, review in enumerate(reviews)
        ],
        source="orcid",
        source_url=f"https://orcid.org/{person.orcid}",
    )
    return person


def enrich(
    conn: sqlite3.Connection,
    person: Person,
    *,
    openalex: OpenAlex | None = None,
    orcid: Orcid | None = None,
) -> Person:
    """One pass over every enrichment source for a single candidate."""
    person = enrich_from_openalex(conn, person, source=openalex)
    refreshed = profile_store.load_person(conn, person.person_id) or person
    refreshed = enrich_from_orcid(conn, refreshed, source=orcid)
    return enrich_reviews(conn, refreshed, source=orcid)


def contact_for(person: Person, *, source: Orcid | None = None) -> Contact:
    """Public addresses and self-published URLs, or nothing.

    A failure here is not worth aborting an enrichment pass over: contact
    details are the most optional field in the dossier.
    """
    if not person.orcid:
        return Contact()
    client = source or Orcid()
    try:
        return client.get_contact(person.orcid)
    except SourceError as error:
        log.warn(f"orcid contact lookup failed for {person.display_name}: {error}")
        return Contact()


def merge_person_rows(existing: list[dict], updates: list[dict]) -> list[dict]:
    """Replace only the people present in a targeted enrichment pass."""
    by_person = {row["person_id"]: row for row in existing}
    by_person.update({row["person_id"]: row for row in updates})
    return list(by_person.values())


def record_doctorate(conn, person, supplied: tuple[str, int | None, int | None, str]) -> None:
    """Store doctorate years read off a bio, with the page that stated them.

    The doctoral-year floor can only be applied to someone whose enrolment year
    is known, and ORCID states one for a minority of candidates. An author
    biography in a published paper usually does — so this is the field that
    makes that rule work at all, and like every other claim it travels with its
    source URL.
    """
    institution, year_from, year_to, source_url = supplied
    # Not defaulted to where they work now: a doctorate is rarely from the same
    # place, and inheriting the current affiliation writes a false alma mater
    # into the record — visible in the shared facts as "PhD, Beihang" for
    # somebody whose only link to Beihang was a mis-parsed author index.
    name = institution or "institution unknown"
    built = Institution.build(name=name)
    profile_store.upsert_institution(conn, built)
    profile_store.record_education(
        conn,
        person.person_id,
        Education(
            inst_id=built.inst_id,
            institution=name,
            degree="Ph.D.",
            year_from=year_from,
            year_to=year_to,
            source="agent_lookup",
            source_url=source_url,
        ),
    )
    person.education.append(
        Education(
            inst_id=built.inst_id,
            institution=name,
            degree="Ph.D.",
            year_from=year_from,
            year_to=year_to,
            source="agent_lookup",
            source_url=source_url,
        )
    )
