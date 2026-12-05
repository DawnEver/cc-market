"""Referee stages that deliver the shortlist: report, import-scholarone, invite."""

from __future__ import annotations

import argparse
import math
from datetime import datetime
from pathlib import Path

from academia.cli.referee import common
from academia.core import log
from academia.core.errors import EXIT_OK, UsageError
from academia.referee import coi as coi_module
from academia.referee import (
    discover,
    geo,
    invitation_list,
    rank,
    report,
    reviewing,
    scholarone,
    scholarone_import,
    shortlist,
)
from academia.referee import emails as email_module
from academia.referee import lookups as lookup_module
from academia.referee import workbook as workbook_module
from academia.referee.policy import load_policy
from academia.referee.workspace import open_workspace
from academia.store import manuscript_store, person_store, profile_store

# ------------------------------------------------------------------ report


def run_report(args: argparse.Namespace) -> int:
    workspace = open_workspace(args.slug)
    state = workspace.load_state()
    profile = common.load_profile(workspace)
    policy = load_policy(state.journal or profile.journal)

    candidate_rows = workspace.read_jsonl(workspace.candidate_dir / "candidates.jsonl")
    coi_rows = {
        row["person_id"]: row for row in workspace.read_jsonl(workspace.audit_dir / "coi.jsonl")
    }
    try:
        email_rows = {
            row["person_id"]: row
            for row in workspace.read_jsonl(workspace.audit_dir / "enrichment.jsonl")
        }
    except UsageError:
        email_rows = {}

    harvested = {row["person_id"]: row["harvested"] for row in candidate_rows}
    with common.session(args) as conn:
        candidates: list[rank.Candidate] = []
        for row in candidate_rows:
            person = profile_store.load_person(conn, row["person_id"])
            if person is None:
                continue
            candidate = rank.Candidate(person=person)
            candidate.evidence = [rank.Evidence.from_dict(e) for e in row["evidence"]]
            # Written since the relevant record became a separate field; an
            # older workspace falls back to its evidence rather than reporting
            # an empty record, which a counting rule would read as a failure.
            candidate.relevant_papers = [
                rank.Evidence.from_dict(e) for e in row.get("relevant_papers") or row["evidence"]
            ]
            candidate.person.topics = discover.topics_for(conn, candidate)

            verdict_row = coi_rows.get(person.person_id)
            if verdict_row:
                candidate.verdict = coi_module.Verdict.from_dict(verdict_row)

            candidate.geo = geo.assess(person, profile.origin_countries, policy)
            candidates.append(
                rank.score_candidate(
                    conn,
                    candidate,
                    profile_topics=profile.primary_topics,
                    profile_methods=profile.methods,
                    policy=policy,
                    now_year=common.now_year(),
                )
            )

        all_ordered = rank.rank(candidates)
        ordered = rank.take(all_ordered, args.top)
        emails, alternates = email_module.report_emails(
            conn, [candidate.person.person_id for candidate in ordered], email_rows
        )

        signals = {
            candidate.person.person_id: reviewing.signals(
                conn,
                candidate,
                policy,
                ms_id=state.ms_id,
                today=datetime.now().date(),
                harvested=harvested[candidate.person.person_id],
            )
            for candidate in ordered
        }
        rows = shortlist.build_rows(ordered, emails, alternates, signals)
        coverage = invitation_list.email_coverage(rows, policy)

        # candidate_scores is the ranking table, and a blocked candidate has no
        # ranking — score_candidate leaves its components empty by design. The
        # block itself is audited in coi_evidence, so nothing is lost here.
        for candidate in ordered:
            if not candidate.blocked:
                manuscript_store.record_score(
                    conn,
                    state.run_id,
                    candidate.person.person_id,
                    candidate.score,
                    candidate.components,
                )

        unknown = [
            row.candidate.person.display_name
            for row in rows
            if row.institution == "unknown" and not row.candidate.blocked
        ]
        written = report.write_all(
            conn, workspace.shortlist_dir, rows, profile, policy, ms_id=state.ms_id
        )
        # The one file that leaves the workspace, built from the audit CSV that
        # was just written so the workbook cannot describe an earlier run.
        deliverable = workspace.deliverable
        try:
            workbook_module.build(written["contact_list_audit"], deliverable, state.journal)
        except PermissionError as error:
            # Excel holds an exclusive lock on an open workbook, and this is the
            # last step of the run: say which file and what to do about it,
            # rather than surfacing errno 13 against a path the user has open.
            raise UsageError(
                f"cannot write {deliverable}: it is open in another program",
                remedy="close it and re-run `academia referee report`",
            ) from error
        # Earlier versions left the workbook beside its CSV, where it read as
        # another working file. Two copies of one deliverable is one too many.
        (workspace.shortlist_dir / "contact-list-audit.xlsx").unlink(missing_ok=True)
        all_people = [candidate.person for candidate in all_ordered]
        resolved = {
            person.person_id
            for person in all_people
            if person_store.emails_of(conn, person.person_id)
        }
        missing = lookup_module.lookup_worklist(all_people, resolved=resolved)
        _, lookup_coverage = lookup_module.annotate_lookup_status(
            missing,
            lookup_module.read_lookup_attempts(workspace.audit_dir / "lookups.jsonl"),
            total=len(all_people),
        )
        coverage_path = workspace.write_json(
            workspace.shortlist_dir / "lookup-coverage.json", lookup_coverage
        )

    state.mark("report")
    workspace.save_state(state)

    payload = {
        "deliverable": str(deliverable),
        "shortlist": str(written["shortlist"]),
        "csv": str(written["csv"]),
        "contact_list": str(written["contact_list"]),
        "dossiers": str(written["dossiers"]),
        "candidates": len(rows),
        "without_affiliation": unknown,
        "email_coverage": coverage,
        "lookup_coverage": lookup_coverage,
        "lookup_coverage_file": str(coverage_path),
    }
    if args.json:
        log.emit(payload)
    else:
        log.info(f"deliverable: {deliverable}")
        log.info(f"shortlist  : {written['shortlist']}")
        log.info(f"dossiers   : {written['dossiers']}")
        if unknown:
            log.warn(
                f"{len(unknown)} shortlisted candidate(s) have no institution recorded: "
                + ", ".join(unknown[:5])
            )
            log.warn("run `academia referee enrich` without --limit, then re-run coi and report")
        if lookup_coverage["never_searched"]:
            log.warn(
                f"contact coverage is not final: {lookup_coverage['never_searched']} "
                "candidate(s) with missing data were never searched"
            )
        for name, label in (("invitable", "recommend + check first"), ("other", "do not invite")):
            part = coverage[name]
            line = (
                f"address coverage, {label}: {part['with_address']}/{part['total']} "
                f"({part['rate']:.1%}), required {part['required']:.0%}"
            )
            if part["met"]:
                log.info(line)
            else:
                log.warn(
                    f"{line} — SHORT by "
                    f"{max(0, math.ceil(part['required'] * part['total']) - part['with_address'])} "
                    "address(es). Run `academia referee contacts`, look the names up, feed them "
                    "back with `enrich --homepages`, then re-run report."
                )
    return EXIT_OK


# -------------------------------------------------------- import-scholarone


def run_import_scholarone(args: argparse.Namespace) -> int:
    """Store a saved ScholarOne Assign Reviewers page against this manuscript.

    Optional input: nothing downstream requires it. It adds the Reviewer
    Locator's candidates and numbers, and this manuscript's invitation
    statuses — which only the editorial system knows.
    """
    workspace = open_workspace(args.slug)
    state = workspace.load_state()
    if not state.ms_id:
        raise UsageError(
            f"no workspace {args.slug!r}",
            remedy=f"run `academia referee init --slug {args.slug}` before importing a page",
        )
    source = Path(args.html).expanduser()
    if not source.exists():
        raise UsageError(
            f"file not found: {source}",
            remedy="save the editorial system's assign page as HTML and pass its path",
        )
    try:
        page = scholarone.parse(source.read_text(encoding="utf-8", errors="replace"))
    except scholarone.NotAnAssignPage as error:
        raise UsageError(
            str(error),
            remedy="save the ScholarOne reviewer-assignment page (not another page) as HTML and pass it",
        ) from error

    candidates_path = workspace.candidate_dir / "candidates.jsonl"
    rows = workspace.read_jsonl(candidates_path) if candidates_path.exists() else []
    with common.session(args) as conn:
        result = scholarone_import.store_page(conn, page, state.ms_id, candidate_rows=rows)
        if candidates_path.exists():
            merged = scholarone_import.merge_candidates(conn, rows, state.ms_id)
    if candidates_path.exists():
        workspace.write_jsonl(candidates_path, merged)

    payload = {
        "locator_suggestions": len(page.suggestions),
        "locator_total": page.locator_total,
        "locator_matched": result.locator,
        "invitees": len(page.invitees),
        "invitees_matched": result.invitees,
        "candidates_added": (len(merged) - len(rows)) if candidates_path.exists() else 0,
    }
    if args.json:
        log.emit(payload)
    else:
        log.info(
            f"reviewer locator: {len(page.suggestions)} of {page.locator_total} shown on the page"
        )
        log.info(f"  matched: {result.locator}")
        log.info(f"reviewer list: {len(page.invitees)} invitee(s); matched: {result.invitees}")
        if not candidates_path.exists():
            log.info("  `academia referee candidates` will add the Locator people to the pool")
    return EXIT_OK


# ------------------------------------------------------------------ status


def run_invite(args: argparse.Namespace) -> int:
    """Record an invitation and its outcome against the manuscript it was for.

    Without this the responsiveness rules have nothing to read: an editor who
    never records an outcome sees the same unresponsive name at the top of every
    shortlist. An outcome left unset stays ``NULL`` rather than becoming a
    ``no``, because a pending invitation is not a refusal.

    The record lands in the accumulating store, keyed by person and manuscript,
    so it is read back for *every* future manuscript rather than only this one.
    Recording the same person and manuscript twice amends that row instead of
    appending a second invitation.
    """
    workspace = open_workspace(args.slug)
    state = workspace.load_state()
    # Bookkeeping should not require a profile: an editor may record an outcome
    # months after the run, against a workspace whose files have moved on.
    ms_id = state.ms_id or common.load_profile(workspace).manuscript_id

    def tri(value: str) -> bool | None:
        return None if not value else value == "yes"

    with common.session(args) as conn:
        person = profile_store.load_person(conn, args.person)
        if person is None:
            raise UsageError(
                f"no candidate '{args.person}' in the store",
                remedy=f"use the person_id column from {workspace.shortlist_dir / 'shortlist.csv'}",
            )
        manuscript_store.record_invitation(
            conn,
            args.person,
            ms_id,
            invited_at=args.invited_at or datetime.now().date().isoformat(),
            responded=tri(args.responded),
            accepted=tri(args.accepted),
            note=args.note,
        )
        history = manuscript_store.invitation_history(conn, args.person)

    payload = {
        "person_id": args.person,
        "name": person.display_name,
        "manuscript_id": ms_id,
        "invitations": len(history),
    }
    if args.json:
        log.emit(payload)
    else:
        log.info(f"recorded: {person.display_name} — {len(history)} invitation(s) on record")
    return EXIT_OK
