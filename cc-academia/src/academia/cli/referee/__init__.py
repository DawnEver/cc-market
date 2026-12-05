"""``academia referee`` — reviewer discovery for an associate editor.

Six stages, each resumable, each writing a numbered directory:

    init -> profile -> search -> candidates -> enrich -> coi -> report

Everything deterministic happens here; a model is only ever asked to phrase a
research summary, never to decide who is conflicted or who is qualified.
"""

from __future__ import annotations

import argparse

from academia.cli.common import add_command, add_task
from academia.cli.referee.discovery import run_candidates, run_init, run_profile, run_search
from academia.cli.referee.screening import run_coi, run_enrich
from academia.cli.referee.shortlist import run_import_scholarone, run_invite, run_report
from academia.cli.referee.state import run_contacts, run_facts, run_status


def _add_facts_flag(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--no-facts-sync",
        action="store_true",
        help="Do not read or write the shared facts folder for this command.",
    )


def register(sub) -> None:
    commands = add_task(
        sub,
        "referee",
        help="Reviewer discovery: manuscript in, evidenced shortlist out.",
        epilog=(
            "Pipeline: init -> profile -> search -> candidates -> enrich -> coi -> report\n"
            "Every stage is resumable; `academia referee status --slug <s>` says what is next."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    init = add_command(
        commands, "init", run_init, help="Create a workspace and write the sanitized record."
    )
    init.add_argument("pdf", nargs="?", help="Manuscript PDF. Read only by this command.")
    init.add_argument("--slug", help="Workspace name; derived from the file or title otherwise.")
    init.add_argument("--title", help="Use instead of a PDF when metadata is supplied by hand.")
    init.add_argument("--abstract", default="")
    init.add_argument("--keywords", default="", help="Comma-separated author keywords.")
    init.add_argument(
        "--authors",
        default="",
        help="Submitting authors, used for conflict screening only: "
        '"Name|Institution|CC; Other Name". Read from the PDF when it has them.',
    )
    init.add_argument("--journal", default="", help="Journal slug, e.g. tie, tii, tte.")
    init.add_argument("--year", type=int)

    profile = add_command(
        commands, "profile", run_profile, help="Derive topics, methods and search queries."
    )
    profile.add_argument(
        "--approve",
        action="store_true",
        help="Record that you have read the queries. Required before search; "
        "editing them afterwards re-arms the gate.",
    )
    profile.add_argument("--slug", required=True)

    search = add_command(
        commands, "search", run_search, help="Run the queries across sources and store the papers."
    )
    search.add_argument("--slug", required=True)
    search.add_argument(
        "--source",
        action="append",
        help="Repeatable: openalex, ieee, semantic_scholar.",
    )
    search.add_argument("--pages", type=int, default=2)
    search.add_argument("--per-page", type=int, default=25)
    search.add_argument("--year-from", type=int)

    candidates = add_command(
        commands, "candidates", run_candidates, help="Score papers, then take their authors."
    )
    candidates.add_argument("--slug", required=True)
    candidates.add_argument(
        "--pool", type=int, default=None, help="Papers to score; overrides journal config."
    )
    candidates.add_argument(
        "--top-papers",
        type=int,
        default=None,
        help="Papers to harvest authors from; overrides journal config.",
    )
    candidates.add_argument("--min-evidence", type=int, default=1)
    _add_facts_flag(candidates)

    enrich = add_command(
        commands, "enrich", run_enrich, help="Affiliation, career history and public email."
    )
    enrich.add_argument("--slug", required=True)
    enrich.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Cap the number enriched (0 = all, the default). Affiliations feed "
        "the conflict rules, so a cap can leave top candidates unscreened.",
    )
    enrich.add_argument(
        "--person-id",
        action="append",
        default=[],
        metavar="PERSON_ID",
        help="Enrich only this candidate. Repeatable; intended for verified lookup retries.",
    )
    enrich.add_argument(
        "--no-email",
        action="store_true",
        help="Skip contact discovery. Nothing is fetched from outside the APIs.",
    )
    enrich.add_argument(
        "--homepage",
        action="append",
        metavar="PERSON_ID=URL",
        help="A page to read for one candidate's address, when ORCID lists none. Repeatable.",
    )
    enrich.add_argument(
        "--homepages",
        metavar="FILE",
        help="JSON answers to a `academia referee contacts` worklist: person_id to a "
        "URL, a list of URLs, or {urls, rank, rank_source}.",
    )
    enrich.add_argument(
        "--browser",
        action="store_true",
        help="Fall back to the shared Playwright session for blocked publisher pages.",
    )
    enrich.add_argument(
        "--browser-profile",
        metavar="DIR",
        help="Dedicated literature-review browser profile carrying login cookies.",
    )
    enrich.add_argument(
        "--browser-channel",
        default="chromium",
        choices=("chromium", "chrome", "msedge"),
        help="Playwright browser channel (default: chromium).",
    )
    _add_facts_flag(enrich)

    coi = add_command(
        commands, "coi", run_coi, help="Run the conflict rules. No model is involved."
    )
    coi.add_argument("--slug", required=True)
    coi.add_argument("--exclude", default="", help="Comma-separated names to block outright.")
    _add_facts_flag(coi)

    report = add_command(commands, "report", run_report, help="Rank and render the shortlist.")
    report.add_argument("--slug", required=True)
    report.add_argument(
        "--top",
        type=int,
        default=0,
        help="Cap the invitable list. Default 0 = everyone, because the "
        "editor picks from a broad slate rather than being handed a few.",
    )
    _add_facts_flag(report)

    contacts = add_command(
        commands,
        "contacts",
        run_contacts,
        help="List candidates still needing an address looked up.",
    )
    contacts.add_argument("--slug", required=True)
    _add_facts_flag(contacts)

    imported = add_command(
        commands,
        "import-scholarone",
        run_import_scholarone,
        help="Store a saved ScholarOne Assign Reviewers page: Locator suggestions "
        "and this manuscript's invitation statuses. Optional.",
    )
    imported.add_argument("--slug", required=True)
    imported.add_argument("html", help="The page saved from the browser (HTML only).")
    _add_facts_flag(imported)

    invite = add_command(
        commands,
        "invite",
        run_invite,
        help="Record that a candidate was invited, and how they answered.",
        description="Invitation history is what makes the next manuscript's "
        "ranking better than this one's, and it is the only evidence the "
        "responsiveness rules have to work with.",
    )
    invite.add_argument("--slug", required=True)
    invite.add_argument("--person", required=True, help="person_id from the shortlist.")
    invite.add_argument("--invited-at", default="", help="ISO date. Defaults to today.")
    invite.add_argument(
        "--responded",
        choices=("yes", "no"),
        default="",
        help="Leave unset while the outcome is still open — an unrecorded "
        "answer is not counted as a silence.",
    )
    invite.add_argument("--accepted", choices=("yes", "no"), default="")
    invite.add_argument("--note", default="", help="Review quality, free text.")
    _add_facts_flag(invite)

    facts = add_command(
        commands,
        "facts",
        run_facts,
        help="Merge and publish the portable facts other devices can share.",
        description="Invitations, verified ranks, addresses, affiliations and "
        "doctorate years are the only things in the store nobody can re-derive. "
        "They are kept as text, one directory per device, in a folder a sync "
        "client can carry between machines. The database itself is never synced: "
        "WAL mode makes a file-level syncer corrupt it silently.",
    )
    facts.add_argument("--dir", help="Override the shared facts folder for this run.")
    facts.add_argument(
        "--export-only", action="store_true", help="Publish this device's facts without merging."
    )
    facts.add_argument(
        "--import-only", action="store_true", help="Merge other devices' facts without publishing."
    )

    status = add_command(commands, "status", run_status, help="Show run state, or list workspaces.")
    status.add_argument("--slug")
