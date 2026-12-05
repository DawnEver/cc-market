"""Render the shortlist an editor actually chooses from.

The design goal is that no line of this report is unattributable. A rank without
evidence, a COI verdict without a rule, or an email without a source URL is worse
than useless to an associate editor who may have to justify the invitation.

Three artefacts:

* ``shortlist.md``  — the table, for reading
* ``shortlist.csv`` — the same rows, for pasting into an editorial system
* ``dossiers/``     — one file per candidate, with the full audit trail
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from academia.referee import trajectory
from academia.referee.coi import CLEAR_WORDING
from academia.referee.export import (
    EXPORT_COLUMNS,
    export_record,
    render_csv,
    render_editorial,
    render_works,
)
from academia.referee.invitation_list import render_audit, render_invitation_list
from academia.referee.policy import Policy
from academia.referee.profile import Profile
from academia.referee.shortlist import Row, email_affiliation_domain
from academia.store import manuscript_store


def render_markdown(
    conn: sqlite3.Connection,
    rows: list[Row],
    profile: Profile,
    policy: Policy,
) -> str:
    out: list[str] = []
    out.append(f"# Reviewer shortlist — {profile.manuscript_id}")
    out.append("")
    out.append(f"Journal: {profile.journal or 'unspecified'}")
    out.append(f"Submission origin: {', '.join(profile.origin_countries) or 'unknown'}")
    out.append(f"Topics: {', '.join(profile.primary_topics) or 'none extracted'}")
    out.append(f"Policy: {', '.join(Path(p).name for p in policy.sources)}")
    out.append("")
    people = [row.candidate.person for row in rows]
    current = trajectory.country_exposure(people, historical=False)
    if current:
        out.append(
            "Current-affiliation countries: "
            + ", ".join(f"{country} {count}" for country, count in current.most_common())
        )
        out.append("")
    historical = trajectory.country_exposure(people, historical=True)
    if historical:
        out.append(
            "Historical institution-country evidence (people may count in multiple countries): "
            + ", ".join(f"{country} {count}" for country, count in historical.most_common())
        )
        out.append("")
    out.append("| " + " | ".join(EXPORT_COLUMNS) + " |")
    out.append("|" + "|".join(["---"] * len(EXPORT_COLUMNS)) + "|")
    for record in (export_record(conn, row) for row in rows):
        cells = [
            str(record[column] if record[column] is not None else "") for column in EXPORT_COLUMNS
        ]
        out.append("| " + " | ".join(cell.replace("|", "\\|") for cell in cells) + " |")
    out.append("")
    out.append(f"\\* Clear means **{CLEAR_WORDING}**. A bibliographic database cannot")
    out.append("prove that no personal, financial or competitive relationship exists.")
    out.append("")
    out.append("Blocked candidates are listed rather than hidden, so it is visible that")
    out.append("an obvious name was considered and why it was set aside.")
    return "\n".join(out) + "\n"


def render_reading_list(rows: list[Row]) -> str:
    """The papers behind the shortlist, most relevant first.

    Assembled once rather than left scattered across dossiers: an editor
    weighing a broad candidate list reads the literature, and the same paper
    frequently qualifies several candidates.
    """
    best: dict[str, list] = {}
    for row in rows:
        for item in row.candidate.evidence:
            name = row.candidate.person.display_name
            entry = best.get(item.paper_id)
            if entry is None:
                best[item.paper_id] = [item.similarity, item.title, item.year, item.url, [name]]
            else:
                entry[0] = max(entry[0], item.similarity)
                if name not in entry[4]:
                    entry[4].append(name)

    out = ["# Reading list — the work behind the shortlist", ""]
    out.append("Papers that qualified one or more candidates, most relevant first.")
    out.append("A paper that qualifies several people is listed once.")
    out.append("")
    for _score, title, year, url, names in sorted(best.values(), key=lambda v: -v[0]):
        heading = f"[{title}]({url})" if url else f"{title} (no link available)"
        out.append(f"- **{heading}** — {year or 'n.d.'}")
        out.append(f"  - qualifies: {', '.join(sorted(names))}")
    if not best:
        out.append("- none recorded")
    out.append("")
    return chr(10).join(out)


def render_dossier(conn: sqlite3.Connection, row: Row) -> str:
    person = row.candidate.person
    out: list[str] = []
    out.append(f"# {person.display_name}")
    out.append("")
    out.append(f"- Position: {row.position}")
    if person.rank_source:
        out.append(f"  - stated at {person.rank_source}")
    out.append(f"- Institution: {row.institution}")
    out.append(f"- Country: {row.country}")
    if person.orcid:
        out.append(f"- ORCID: https://orcid.org/{person.orcid}")
    out.append(
        f"- Identity resolved by: {person.resolution_method} (confidence {person.confidence:.2f})"
    )
    if row.email.found:
        out.append(f"- Email: {row.email.email}")
        out.append(f"  - source: {row.email.source} ({row.email.source_url or 'no url'})")
        out.append(f"  - confidence: {row.email.confidence:.2f}")
        signal = email_affiliation_domain(person, row.email.email)
        if signal == "mismatch":
            out.append("  - recency signal: domain differs from the current-affiliation page")
    else:
        out.append("- Email: not found — no public professional address was located")
        out.append("  - no address is guessed from a name/domain pattern")
    out.append("")

    if person.education:
        out.append("## Background")
        out.append("")
        for entry in person.education:
            years = (
                "–".join(str(y) for y in (entry.year_from, entry.year_to) if y) or "dates unknown"
            )
            degree = entry.degree or "degree unknown"
            out.append(f"- {degree}, {entry.institution or 'institution unknown'} ({years})")
            out.append(f"  - source: {entry.source} {entry.source_url}")
        out.append("")
    else:
        out.append("## Background")
        out.append("")
        out.append("Not recorded. ORCID carries an education section for a minority of")
        out.append("researchers, and nothing here is inferred.")
        out.append("")

    steps = trajectory.build(person)
    if steps:
        out.append("## Institutional trajectory")
        out.append("")
        for step in steps:
            country = f", {step.country}" if step.country else ""
            source = f" — {step.source} {step.source_url}".rstrip() if step.source else ""
            out.append(f"- **{step.kind}**: {step.institution}{country} ({step.years}){source}")
        out.append("")
    if note := trajectory.quality_note(person):
        out.append(f"> Data-quality warning: {note}. OpenAlex history is publication-affiliation")
        out.append("> evidence, not proof of employment, nationality or ethnicity.")
        out.append("")

    out.append("## Why this candidate")
    out.append("")
    if row.candidate.components:
        for name, value in sorted(row.candidate.components.items(), key=lambda kv: -kv[1]):
            out.append(f"- {name}: {value:.2f}")
    else:
        out.append("- not scored (excluded before scoring)")
    out.append("")

    out.append("## Evidence")
    out.append("")
    for item in row.candidate.evidence:
        title = f"[{item.title}]({item.url})" if item.url else item.title
        out.append(
            f"- [{item.year or 'n.d.'}] {title} "
            f"({item.position} author, similarity {item.similarity:.2f})"
        )
    if not row.candidate.evidence:
        out.append("- none recorded")
    out.append("")

    out.append("## Conflict-of-interest audit")
    out.append("")
    verdict = row.candidate.verdict
    if verdict is None or not verdict.findings:
        out.append(f"- {CLEAR_WORDING}")
        out.append("- checks run: manuscript authorship, exclusion list, co-authorship window,")
        out.append(
            "  institutional overlap, shared doctorate, advisor relationship, citation density"
        )
    else:
        for finding in verdict.findings:
            out.append(f"- **{finding.status}** {finding.rule}")
            for key, value in finding.evidence.items():
                out.append(f"  - {key}: {value}")
    out.append("")

    if row.candidate.notes:
        out.append("## Notes")
        out.append("")
        for note in row.candidate.notes:
            out.append(f"- {note}")
        out.append("")

    history = manuscript_store.invitation_history(conn, person.person_id)
    if history:
        out.append("## Previous invitations")
        out.append("")
        for entry in history:
            state = (
                "accepted"
                if entry["accepted"]
                else ("responded" if entry["responded"] else "no response")
            )
            out.append(f"- {entry['ms_id']} ({entry['invited_at']}): {state}")
        out.append("")

    return "\n".join(out) + "\n"


def write_all(
    conn: sqlite3.Connection,
    directory: Path,
    rows: list[Row],
    profile: Profile,
    policy: Policy,
    *,
    ms_id: str = "",
) -> dict[str, Path]:
    directory.mkdir(parents=True, exist_ok=True)
    dossier_dir = directory / "dossiers"
    dossier_dir.mkdir(parents=True, exist_ok=True)
    # Dossier filenames carry the rank, so a re-run after tuning the profile
    # would otherwise leave last run's ranking sitting beside this one's. The
    # rank is not two digits wide: a pool of 166 reaches three, and a pattern
    # that assumed two left every hundredth-and-later dossier behind to be read
    # as part of this shortlist.
    for previous in dossier_dir.glob("[0-9]*-person-*.md"):
        previous.unlink()

    shortlist = directory / "shortlist.md"
    shortlist.write_text(render_markdown(conn, rows, profile, policy), encoding="utf-8")

    csv_path = directory / "shortlist.csv"
    csv_path.write_text(render_csv(conn, rows), encoding="utf-8-sig")

    # Older versions emitted six normalized detail CSVs. The comprehensive
    # shortlist now embeds those one-to-many records as JSON cells, so delete
    # stale files rather than leaving the output directory looking current.
    for obsolete in (
        "institutions.csv",
        "education.csv",
        "emails.csv",
        "evidence.csv",
        "coi-findings.csv",
        "invitations.csv",
    ):
        (directory / obsolete).unlink(missing_ok=True)

    invitations = directory / "invitation-list.csv"
    invitations.write_text(render_invitation_list(rows, policy), encoding="utf-8-sig")

    audit = directory / "invitation-list-audit.csv"
    audit.write_text(render_audit(rows, policy), encoding="utf-8-sig")

    works = directory / "works.csv"
    works.write_text(render_works(conn, ms_id, rows), encoding="utf-8-sig")

    editorial = directory / "editorial-reviewers.csv"
    summary = directory / "editorial-summary.csv"
    if (rendered := render_editorial(conn, ms_id, rows)) is not None:
        editorial.write_text(rendered[0], encoding="utf-8-sig")
        summary.write_text(rendered[1], encoding="utf-8-sig")
    else:
        editorial.unlink(missing_ok=True)
        summary.unlink(missing_ok=True)

    reading = directory / "reading-list.md"
    reading.write_text(render_reading_list(rows), encoding="utf-8")

    for row in rows:
        name = f"{row.rank:02d}-{row.candidate.person.person_id}.md"
        (dossier_dir / name).write_text(render_dossier(conn, row), encoding="utf-8")

    return {
        "shortlist": shortlist,
        "csv": csv_path,
        "invitation_list": invitations,
        "invitation_list_audit": audit,
        "works": works,
        "reading_list": reading,
        "dossiers": dossier_dir,
    }
