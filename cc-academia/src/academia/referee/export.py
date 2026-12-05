"""The spreadsheet exports: the comprehensive shortlist CSV and the editorial-system tables."""

from __future__ import annotations

import csv
import io
import json
import sqlite3

from academia.referee import reviewing, trajectory
from academia.referee.coi import CLEAR_WORDING
from academia.referee.shortlist import Row, email_affiliation_domain, profile_url
from academia.store import manuscript_store, person_store

EXPORT_COLUMNS = (
    "rank",
    "reviewer",
    "person_id",
    "profile_url",
    "orcid",
    "openalex_id",
    "ieee_author_id",
    "identity_method",
    "identity_confidence",
    "position",
    "position_source",
    "current_institution",
    "current_country",
    "current_year_from",
    "current_year_to",
    "current_source",
    "current_source_url",
    "historical_institution_count",
    "historical_country_count",
    "education_count",
    "score",
    "blocked",
    "coi_status",
    "coi_summary",
    "coi_finding_count",
    "evidence_count",
    "best_similarity",
    "evidence_year_from",
    "evidence_year_to",
    "component_topic",
    "component_method",
    "component_recent_expertise",
    "component_publication_evidence",
    "component_geographic",
    "component_activity",
    "email",
    "email_found",
    "email_source",
    "email_confidence",
    "email_source_url",
    "email_affiliation_domain",
    "email_alternate",
    "email_alternate_source",
    "email_alternate_source_url",
    "notes",
    "data_quality_warning",
    "invitation_count",
    "response_count",
    "acceptance_count",
    "institutions_json",
    "education_json",
    "emails_json",
    "evidence_json",
    "coi_findings_json",
    "invitations_json",
    *reviewing.COLUMNS,
)


def export_record(conn: sqlite3.Connection, row: Row) -> dict[str, object]:
    candidate = row.candidate
    person = candidate.person
    current = person.current_affiliation
    steps = trajectory.build(person)
    historical = [step for step in steps if step.kind != "current"]
    years = [item.year for item in candidate.evidence if item.year]
    verdict = candidate.verdict
    findings = verdict.findings if verdict else []
    invitations = manuscript_store.invitation_history(conn, person.person_id)
    education = person.education
    components = candidate.components
    institutions = [
        {
            "kind": step.kind,
            "institution": step.institution,
            "country": step.country,
            "year_from": step.year_from,
            "year_to": step.year_to,
            "source": step.source,
            "source_url": step.source_url,
        }
        for step in steps
    ]
    education_records = [
        {
            "institution": entry.institution,
            "degree": entry.degree,
            "field": entry.field,
            "year_from": entry.year_from,
            "year_to": entry.year_to,
            "advisor_person_id": entry.advisor_person_id,
            "source": entry.source,
            "source_url": entry.source_url,
        }
        for entry in education
    ]
    email_records = [
        {
            "email": item["email"],
            "source": item["source"],
            "source_url": item["source_url"] or "",
            "confidence": item["confidence"],
            "selected": item["email"] == row.email.email,
            "affiliation_domain": email_affiliation_domain(person, item["email"]),
        }
        for item in person_store.emails_of(conn, person.person_id)
    ]
    evidence_records = [
        {
            "paper_id": item.paper_id,
            "title": item.title,
            "year": item.year,
            "doi": item.doi,
            "url": item.url,
            "similarity": item.similarity,
        }
        for item in candidate.evidence
    ]
    finding_records = [
        {"rule": finding.rule, "status": finding.status, "evidence": finding.evidence}
        for finding in findings
    ]
    invitation_records = [
        {
            "manuscript_id": item["ms_id"],
            "invited_at": item["invited_at"],
            "responded": item["responded"],
            "accepted": item["accepted"],
        }
        for item in invitations
    ]

    def packed(value) -> str:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)

    return {
        "rank": row.rank,
        "reviewer": person.display_name,
        "person_id": person.person_id,
        "profile_url": profile_url(candidate),
        "orcid": person.orcid,
        "openalex_id": person.openalex_id,
        "ieee_author_id": person.ieee_author_id,
        "identity_method": person.resolution_method,
        "identity_confidence": round(person.confidence, 3),
        "position": row.position,
        "position_source": person.rank_source,
        "current_institution": current.institution if current else "",
        "current_country": current.country_code if current else "",
        "current_year_from": current.year_from if current else None,
        "current_year_to": current.year_to if current else None,
        "current_source": current.source if current else "",
        "current_source_url": current.source_url if current else "",
        "historical_institution_count": len(historical),
        "historical_country_count": len({step.country for step in historical if step.country}),
        "education_count": len(education),
        "score": "" if candidate.blocked else round(candidate.score, 6),
        "blocked": candidate.blocked,
        "coi_status": candidate.coi_status,
        "coi_summary": verdict.summary() if verdict else CLEAR_WORDING,
        "coi_finding_count": len(findings),
        "evidence_count": len(candidate.evidence),
        "best_similarity": max((item.similarity for item in candidate.evidence), default=0.0),
        "evidence_year_from": min(years) if years else None,
        "evidence_year_to": max(years) if years else None,
        "component_topic": components.get("topic", ""),
        "component_method": components.get("method", ""),
        "component_recent_expertise": components.get("recent_expertise", ""),
        "component_publication_evidence": components.get("publication_evidence", ""),
        "component_geographic": components.get("geographic", ""),
        "component_activity": components.get("activity", ""),
        "email": row.email.email,
        "email_found": row.email.found,
        "email_source": row.email.source,
        "email_confidence": row.email.confidence,
        "email_source_url": row.email.source_url,
        "email_affiliation_domain": email_affiliation_domain(person, row.email.email),
        "email_alternate": row.alternate.email,
        "email_alternate_source": row.alternate.source if row.alternate.found else "",
        "email_alternate_source_url": row.alternate.source_url,
        "notes": ";".join(candidate.notes),
        "data_quality_warning": trajectory.quality_note(person),
        "invitation_count": len(invitations),
        "response_count": sum(bool(item["responded"]) for item in invitations),
        "acceptance_count": sum(bool(item["accepted"]) for item in invitations),
        "institutions_json": packed(institutions),
        "education_json": packed(education_records),
        "emails_json": packed(email_records),
        "evidence_json": packed(evidence_records),
        "coi_findings_json": packed(finding_records),
        "invitations_json": packed(invitation_records),
        **{column: row.signals.get(column, "") for column in reviewing.COLUMNS},
    }


def render_csv(conn: sqlite3.Connection, rows: list[Row]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=EXPORT_COLUMNS, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow(export_record(conn, row))
    return buffer.getvalue()


def detail_csv(columns: tuple[str, ...], records: list[dict[str, object]]) -> str:
    """Render a normalized Excel-friendly detail table without nested cells."""
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    writer.writerows(records)
    return buffer.getvalue()


EDITORIAL_COLUMNS = (
    "order",
    "reviewer",
    "affiliation",
    "orcid_url",
    "status",
    "invited",
    "agreed",
    "declined",
    "due",
    "returned",
    "days_in_review",
    "decision_letter",
    "match_method",
    "in_candidate_pool",
)
SUMMARY_COLUMNS = ("item", "value")
WORKS_COLUMNS = ("reviewer", "found_by", "source", "title", "venue", "year", "doi_url", "authors")


def render_editorial(
    conn: sqlite3.Connection, ms_id: str, rows: list[Row]
) -> tuple[str, str] | None:
    """This manuscript's reviewer list and the editorial system's own tally.

    ``None`` when no page was imported: the editorial system is the only
    source of these, and an empty sheet would read as "nobody invited".
    """
    invitations = manuscript_store.editorial_invitations(conn, ms_id)
    imported = manuscript_store.editorial_import(conn, ms_id)
    if not invitations and not imported:
        return None
    pool = {row.candidate.person.person_id for row in rows}
    records = []
    for item in invitations:
        data = item["data"]
        records.append(
            {
                "order": data.get("order"),
                "reviewer": data.get("name", ""),
                "affiliation": data.get("affiliation", ""),
                "orcid_url": f"https://orcid.org/{data['orcid']}" if data.get("orcid") else "",
                "status": data.get("status", ""),
                "invited": data.get("invited", ""),
                "agreed": data.get("agreed", ""),
                "declined": data.get("declined", ""),
                "due": data.get("due", ""),
                "returned": data.get("returned", ""),
                "days_in_review": data.get("days_in_review"),
                "decision_letter": data.get("decision_letter"),
                "match_method": item["match_method"],
                "in_candidate_pool": item["person_id"] in pool,
            }
        )
    summary = [
        {"item": "Manuscript", "value": imported.get("manuscript_ref", "")},
        {"item": "Submitted", "value": imported.get("submitted", "")},
        {"item": "Last updated", "value": imported.get("last_updated", "")},
        *(
            {"item": f"ScholarOne: {name}", "value": count}
            for name, count in (imported.get("summary") or {}).items()
        ),
        {
            "item": "Reviewer Locator candidates shown on the page / found",
            "value": f"{imported.get('locator_shown', 0)} / {imported.get('locator_total', 0)}",
        },
    ]
    return detail_csv(EDITORIAL_COLUMNS, records), detail_csv(SUMMARY_COLUMNS, summary)


def render_works(conn: sqlite3.Connection, ms_id: str, rows: list[Row]) -> str:
    """The works behind each candidate: this run's closest first, then the Locator's."""
    locator = {
        item["person_id"]: item["data"]
        for item in manuscript_store.locator_suggestions(conn, ms_id)
    }
    records = []
    for row in rows:
        person = row.candidate.person
        found_by = row.signals.get("found_by", "ours")
        closest = sorted(row.candidate.evidence, key=lambda e: -e.similarity)
        for item in closest[: reviewing.WORKS_SHOWN]:
            records.append(
                {
                    "reviewer": person.display_name,
                    "found_by": found_by,
                    "source": "this run",
                    "title": item.title,
                    "venue": item.venue,
                    "year": item.year,
                    "doi_url": f"https://doi.org/{item.doi}" if item.doi else item.url,
                    "authors": "",
                }
            )
        for work in (locator.get(person.person_id) or {}).get("works") or []:
            records.append(
                {
                    "reviewer": person.display_name,
                    "found_by": found_by,
                    "source": "Reviewer Locator",
                    "title": work.get("title", ""),
                    "venue": work.get("venue", ""),
                    "year": work.get("year"),
                    "doi_url": f"https://doi.org/{work['doi']}" if work.get("doi") else "",
                    "authors": work.get("authors", ""),
                }
            )
    return detail_csv(WORKS_COLUMNS, records)
