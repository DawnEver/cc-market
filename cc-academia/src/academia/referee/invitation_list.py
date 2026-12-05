"""Who an invitation can go to: the invitation list, its recommendation classes, email coverage and the per-rule audit."""

from __future__ import annotations

from typing import Any

from academia.referee import eligibility as eligibility_module
from academia.referee import reviewing
from academia.referee.eligibility import invitation_readiness
from academia.referee.export import detail_csv
from academia.referee.policy import Policy
from academia.referee.shortlist import Row, email_affiliation_domain, profile_url

#: The three columns an editorial system asks for when an invitation goes out.
CONTACT_COLUMNS = ("reviewer", "institution", "email", "status", "decision_reason")


def render_invitation_list(rows: list[Row], policy: Policy) -> str:
    """Name, email, institution — the paste-into-the-system version.

    Blocked candidates are the one thing left out. They stay in every other
    export because an editor needs to see that an obvious name was considered,
    but a list whose only purpose is to address invitations must not carry
    somebody the conflict rules removed.

    A candidate without an address stays, with the cell reading ``not found``:
    they are still invitable through the editorial system, and a silently
    shorter list would misrepresent the shortlist.
    """
    records = []
    for row in rows:
        if row.already_invited:
            # Already asked on this manuscript: this list addresses new
            # invitations, and the decision sheet shows where they stand.
            continue
        decision = invitation_readiness(
            row.candidate,
            row.email,
            domain_status=email_affiliation_domain(row.candidate.person, row.email.email),
            min_confidence=policy.min_identity_confidence,
        )
        records.append(
            {
                "reviewer": row.candidate.person.display_name,
                "institution": row.institution,
                "email": row.email.email if row.email.found else "not found",
                "status": decision.status,
                "decision_reason": "; ".join(decision.reasons),
            }
        )
    return detail_csv(CONTACT_COLUMNS, records)


#: Three states, not a yes/no. Somebody who meets every rule but whose address
#: could not be checked against their institution is neither a recommendation
#: nor a rejection, and a boolean column has to lie about one of them.
RECOMMENDATION = {
    "eligible": "recommend",
    "manual_review": "check_first",
    "rejected": "do_not_invite",
}

#: Somebody already invited on this manuscript is not proposed again, in
#: whatever state their invitation is. Bookkeeping, not a verdict: no rule
#: judged them, so it never names a blocking reason.
ALREADY_INVITED = "already_invited"


def recommendation_of(row: Row, status: str) -> str:
    return ALREADY_INVITED if row.already_invited else RECOMMENDATION[status]


#: The classes an invitation can still go to. Everything else has been excluded
#: by a rule, so a missing address there does not block the run.
INVITABLE = ("recommend", "check_first")

#: Coverage a run is judged by when the policy states no number. The gap between
#: them is the point: an address the editor cannot find is a reason to look
#: harder for somebody they can invite, and merely a note for somebody a rule
#: already removed.
DEFAULT_COVERAGE = {"invitable_email": 0.90, "other_email": 0.60}


def email_coverage(rows: list[Row], policy: Policy) -> dict[str, Any]:
    """The share of each recommendation class that carries an address.

    Two bars rather than one. A shortlist that is 90% reachable overall and
    missing the single candidate the editor most wanted is not covered, and
    nothing in an aggregate rate says which name that would have been — so the
    classes that can still be invited carry the higher bar.

    What the numbers are is policy (``[coverage]``), not a constant here. The
    run reports the rate it reached against the rate it was held to; it does not
    decide that a shortfall is acceptable.
    """
    classes: dict[str, list[bool]] = {name: [] for name in ("invitable", "other")}
    for row in rows:
        decision = invitation_readiness(
            row.candidate,
            row.email,
            domain_status=email_affiliation_domain(row.candidate.person, row.email.email),
            min_confidence=policy.min_identity_confidence,
        )
        label = recommendation_of(row, decision.status)
        classes["invitable" if label in INVITABLE else "other"].append(row.email.found)

    summary: dict[str, Any] = {}
    for name, found in classes.items():
        total = len(found)
        with_address = sum(found)
        # No candidates in a class is not a failure: nothing was missed.
        rate = (with_address / total) if total else 1.0
        required = policy.coverage(f"{name}_email", DEFAULT_COVERAGE[f"{name}_email"])
        summary[name] = {
            "with_address": with_address,
            "total": total,
            "rate": round(rate, 4),
            "required": required,
            "met": rate >= required,
        }
    summary["met"] = all(summary[name]["met"] for name in ("invitable", "other"))
    return summary


#: Identity first, then the decision, then one block per rule. Order matters
#: only for reading: the workbook groups on these names.
AUDIT_IDENTITY = (
    "rank",
    "reviewer",
    "email",
    "institution",
    "current_country",
    "profile_url",
)

#: Columns that state a policy threshold rather than a fact about a person.
#: Every rule names its thresholds with one of these endings, so a workbook can
#: tell "3 papers required" from "3 papers found" without a list of exceptions.
THRESHOLD_SUFFIXES = ("_minimum", "_maximum", "_window_years", "_countries")


def render_audit(rows: list[Row], policy: Policy) -> str:
    """One row per candidate, one column per thing a rule looked at.

    The counterpart to the shortlist: the shortlist says who to invite, this
    says why everybody else was not. Every column comes from a rule that
    actually ran — the verdict it reached, the numbers it compared and the
    threshold it compared them against — so a run whose policy differs produces
    a differently shaped file rather than a file with misleading headings.

    Two things stay out. The rules that were switched off contribute nothing,
    because a column of blanks reads as a rule that found nothing wrong. And
    ``person_id`` is absent: it identifies a row in a store nobody reading a
    spreadsheet has, and the reviewer's name is the identity that matters here.
    """
    columns: list[str] = [*AUDIT_IDENTITY, "recommendation", "filter_coi"]
    # Locator columns exist only where a page was imported: a column of blanks
    # would read as "Web of Science knows nothing about anybody".
    with_locator = any(row.has_locator for row in rows)
    signal_columns = [c for c in reviewing.COLUMNS if with_locator or not c.startswith("locator_")]
    seen = set(columns)
    records: list[dict[str, object]] = []

    for row in rows:
        candidate = row.candidate
        person = candidate.person
        verdict = candidate.verdict
        decision = invitation_readiness(
            candidate,
            row.email,
            domain_status=email_affiliation_domain(person, row.email.email),
            min_confidence=policy.min_identity_confidence,
        )
        record: dict[str, object] = {
            "rank": row.rank,
            "reviewer": person.display_name,
            "email": row.email.email if row.email.found else "",
            "institution": row.institution,
            "current_country": person.country_code or "",
            "profile_url": profile_url(candidate),
            "recommendation": recommendation_of(row, decision.status),
            # Three states, not two. A REVIEW-level conflict does not exclude
            # anybody — it asks for a human — and collapsing it into FILTERED
            # printed "Conflict of interest with the authors" in the workbook's
            # blocking-reason column against candidates who were still
            # invitable. Anyone filtering that column for blanks lost them.
            "filter_coi": verdict.status if verdict else "CLEAR",
            "filter_coi_severity": {"CLEAR": 0, "REVIEW": 1, "BLOCK": 2}.get(
                verdict.status if verdict else "CLEAR", 0
            ),
            "filter_coi_finding_count": len(verdict.findings) if verdict else 0,
        }
        for name in ("filter_coi_severity", "filter_coi_finding_count"):
            if name not in seen:
                columns.append(name)
                seen.add(name)

        if candidate.geo is not None:
            record["filter_author_country_reference"] = candidate.geo.describe()
            record["filter_author_country_cross_region"] = int(candidate.geo.cross_region)
            for name in (
                "filter_author_country_reference",
                "filter_author_country_cross_region",
            ):
                if name not in seen:
                    columns.append(name)
                    seen.add(name)

        details: list[str] = []
        for outcome in candidate.eligibility.outcomes if candidate.eligibility else []:
            verdict_column = f"filter_{outcome.rule}"
            record[verdict_column] = eligibility_module.verdict_of(outcome)
            if verdict_column not in seen:
                columns.append(verdict_column)
                seen.add(verdict_column)
            for key, value in outcome.facts.items():
                column = f"filter_{key}"
                record[column] = value
                if column not in seen:
                    columns.append(column)
                    seen.add(column)
            details.append(outcome.detail)

        for column in signal_columns:
            if column in row.signals:
                record[column] = row.signals[column]
                if column not in seen:
                    columns.append(column)
                    seen.add(column)
        record["filter_details"] = "; ".join(details)
        records.append(record)

    if "filter_details" not in seen:
        columns.append("filter_details")

    # A threshold belongs to the run, not to a person, so it is stated on every
    # row — including the rows of candidates a conflict removed before any rule
    # could measure them. Everything else that is missing stays missing: a rule
    # that did not run for somebody is a gap in the record, not a zero.
    thresholds = {
        column: value
        for column in columns
        if column.endswith(THRESHOLD_SUFFIXES)
        for value in (next((r[column] for r in records if column in r), None),)
        if value is not None
    }
    return detail_csv(
        tuple(columns),
        [{c: r.get(c, thresholds.get(c, "")) for c in columns} for r in records],
    )
