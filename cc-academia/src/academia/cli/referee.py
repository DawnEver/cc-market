"""``academia-referee`` — reviewer discovery for an associate editor.

Six stages, each resumable, each writing a numbered directory:

    init -> profile -> search -> candidates -> enrich -> coi -> report

Everything deterministic happens here; a model is only ever asked to phrase a
research summary, never to decide who is conflicted or who is qualified.
"""

from __future__ import annotations

import argparse
import contextlib
import math
import shutil
from datetime import datetime
from pathlib import Path

from academia import __version__
from academia.cli.dispatch import add_common
from academia.core import environment, log, paths
from academia.core.errors import EXIT_OK, UsageError
from academia.core.models import stable_id
from academia.core.text import title_hash
from academia.documents.manuscript import Sanitized, parse_author_spec
from academia.referee import coi as coi_module
from academia.referee import contact as contact_module
from academia.referee import discover, geo, rank, report, reviewing, scholarone
from academia.referee import enrich as enrich_module
from academia.referee import lookups as lookup_module
from academia.referee import workbook as workbook_module
from academia.referee.policy import load_policy
from academia.referee.profile import (
    Profile,
    build_profile,
    ingest_pdf,
    load_sanitized,
    queries_fingerprint,
    require_approved_queries,
    write_sanitized,
)
from academia.referee.workspace import find_workspace_for, open_workspace, slugify
from academia.store import db, facts
from academia.store import repository as repo


def _add_facts_flag(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--no-facts-sync",
        action="store_true",
        help="Do not read or write the shared facts folder for this command.",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="academia-referee",
        description="Reviewer discovery: manuscript in, evidenced shortlist out.",
        epilog=(
            "Pipeline: init -> profile -> search -> candidates -> enrich -> coi -> report\n"
            "Every stage is resumable; `academia-referee status --slug <s>` says what is next."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"cc-academia {__version__}")
    sub = parser.add_subparsers(dest="command")

    init = sub.add_parser("init", help="Create a workspace and write the sanitized record.")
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
    add_common(init)

    profile = sub.add_parser("profile", help="Derive topics, methods and search queries.")
    profile.add_argument(
        "--approve",
        action="store_true",
        help="Record that you have read the queries. Required before search; "
        "editing them afterwards re-arms the gate.",
    )
    profile.add_argument("--slug", required=True)
    add_common(profile)

    search = sub.add_parser("search", help="Run the queries across sources and store the papers.")
    search.add_argument("--slug", required=True)
    search.add_argument(
        "--source",
        action="append",
        help="Repeatable: openalex, ieee, semantic_scholar.",
    )
    search.add_argument("--pages", type=int, default=2)
    search.add_argument("--per-page", type=int, default=25)
    search.add_argument("--year-from", type=int)
    add_common(search)

    candidates = sub.add_parser("candidates", help="Score papers, then take their authors.")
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
    add_common(candidates)

    enrich = sub.add_parser("enrich", help="Affiliation, career history and public email.")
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
        help="JSON answers to a `academia-referee contacts` worklist: person_id to a "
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
    add_common(enrich)

    coi = sub.add_parser("coi", help="Run the conflict rules. No model is involved.")
    coi.add_argument("--slug", required=True)
    coi.add_argument("--exclude", default="", help="Comma-separated names to block outright.")
    _add_facts_flag(coi)
    add_common(coi)

    report = sub.add_parser("report", help="Rank and render the shortlist.")
    report.add_argument("--slug", required=True)
    report.add_argument(
        "--top",
        type=int,
        default=0,
        help="Cap the invitable list. Default 0 = everyone, because the "
        "editor picks from a broad slate rather than being handed a few.",
    )
    _add_facts_flag(report)
    add_common(report)

    contacts = sub.add_parser(
        "contacts", help="List candidates still needing an address looked up."
    )
    contacts.add_argument("--slug", required=True)
    _add_facts_flag(contacts)
    add_common(contacts)

    imported = sub.add_parser(
        "import-scholarone",
        help="Store a saved ScholarOne Assign Reviewers page: Locator suggestions "
        "and this manuscript's invitation statuses. Optional.",
    )
    imported.add_argument("--slug", required=True)
    imported.add_argument("html", help="The page saved from the browser (HTML only).")
    _add_facts_flag(imported)
    add_common(imported)

    invite = sub.add_parser(
        "invite",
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
    add_common(invite)

    facts = sub.add_parser(
        "facts",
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
    add_common(facts)

    status = sub.add_parser("status", help="Show run state, or list workspaces.")
    status.add_argument("--slug")
    add_common(status)

    return parser


def handlers() -> dict:
    return {
        "init": run_init,
        "profile": run_profile,
        "search": run_search,
        "candidates": run_candidates,
        "enrich": run_enrich,
        "coi": run_coi,
        "report": run_report,
        "contacts": run_contacts,
        "invite": run_invite,
        "import-scholarone": run_import_scholarone,
        "facts": run_facts,
        "status": run_status,
    }


def _now_year() -> int:
    return datetime.now().year


def _session(args: argparse.Namespace):
    """The facts-synced store session, unless the command was given --no-facts-sync."""
    return facts.synced_session(sync=not getattr(args, "no_facts_sync", False))


def _sources(names: list[str] | None):
    from academia.sources import get_source

    chosen = names or ["openalex", "ieee", "semantic_scholar"]
    return [get_source(name) for name in chosen]


# --------------------------------------------------------------------- init


def run_init(args: argparse.Namespace) -> int:
    """Create the workspace and produce the sanitized record.

    This is the only command permitted to read the raw PDF. Everything
    downstream reads ``1-manuscript/sanitized.json``, which is what keeps the
    manuscript body out of any model context regardless of host.
    """
    if args.pdf:
        pdf = Path(args.pdf).expanduser().resolve()
        if not pdf.exists():
            raise UsageError(f"file not found: {pdf}")
        slug = slugify(args.slug or pdf.stem)
    else:
        if not args.title:
            raise UsageError("provide a PDF path, or --title with --abstract")
        pdf = None
        slug = slugify(args.slug or args.title)

    # Read the manuscript before creating anything, so a refusal below cannot
    # leave a half-made workspace behind.
    if pdf is not None:
        sanitized = ingest_pdf(pdf)
    else:
        sanitized = Sanitized(
            title=args.title,
            abstract=args.abstract or "",
            keywords=[k.strip() for k in (args.keywords or "").split(",") if k.strip()],
            journal=args.journal or "",
            year=args.year or _now_year(),
            authors=parse_author_spec(args.authors),
        )

    if args.journal:
        sanitized.journal = args.journal
    # A PDF carries no submission year, and a year of 0 would widen the
    # co-authorship window to everything ever published.
    sanitized.year = args.year or sanitized.year or _now_year()
    if declared := parse_author_spec(getattr(args, "authors", None)):
        sanitized.authors = declared

    # One manuscript, one workspace. Two would mean two candidate pools and two
    # shortlists that can disagree, with nothing to say which is current.
    if existing := find_workspace_for(title_hash(sanitized.title), excluding=slug):
        raise UsageError(
            f"this manuscript already has a workspace: {existing}\n"
            f"  Continue it:  academia-referee status --slug {existing}\n"
            "  Or remove that workspace first if you meant to start over."
        )

    workspace = open_workspace(slug, create=True)
    if pdf is not None and workspace.raw_pdf.resolve() != pdf:
        shutil.copy2(pdf, workspace.raw_pdf)

    write_sanitized(workspace, sanitized)
    state = workspace.load_state()
    state.slug = slug
    state.journal = args.journal or sanitized.journal
    state.ms_id = stable_id("ms", sanitized.title_hash)
    state.mark("init")
    workspace.save_state(state)

    payload = {
        "slug": slug,
        "workspace": str(workspace.root),
        "ms_id": state.ms_id,
        "sanitized": str(workspace.sanitized_path),
        "next": "academia-referee profile --slug " + slug,
    }
    if args.json:
        log.emit(payload)
    else:
        log.info(f"workspace ready: {workspace.root}")
        log.info(f"  sanitized record: {workspace.sanitized_path}")
        log.info(f"  next: {payload['next']}")
    return EXIT_OK


# ------------------------------------------------------------------ profile


def run_profile(args: argparse.Namespace) -> int:
    workspace = open_workspace(args.slug)
    state = workspace.load_state()

    # --approve records that a human read the queries. It never regenerates
    # them, or approving would discard the edits being approved.
    if getattr(args, "approve", False):
        profile = _load_profile(workspace)
        state.approved_queries = queries_fingerprint(profile.queries)
        state.mark("profile")
        workspace.save_state(state)
        payload = {
            "approved": len(profile.queries),
            "fingerprint": state.approved_queries,
            "next": f"academia-referee search --slug {args.slug}",
        }
        if args.json:
            log.emit(payload)
        else:
            log.info(f"{len(profile.queries)} queries approved")
            log.info(f"  next: {payload['next']}")
        return EXIT_OK

    sanitized = load_sanitized(workspace)

    profile = build_profile(sanitized, manuscript_id=state.ms_id, journal=state.journal)
    workspace.write_json(workspace.profile_path, profile.to_dict())
    # Regenerating invalidates any previous approval.
    state.approved_queries = ""

    with _session(args) as conn:
        repo.create_manuscript(
            conn,
            ms_id=profile.manuscript_id,
            journal=profile.journal,
            title_hash=profile.title_hash,
            origin_countries=profile.origin_countries,
        )
        for author in sanitized.authors:
            repo.add_manuscript_author(
                conn,
                profile.manuscript_id,
                name=author.name,
                affiliation=author.affiliation,
                country=author.country,
            )

    state.mark("profile")
    workspace.save_state(state)

    payload = {
        "manuscript_id": profile.manuscript_id,
        "topics": profile.primary_topics,
        "methods": profile.methods,
        "queries": [q.expression for q in profile.queries],
        "origin_countries": profile.origin_countries,
    }
    if args.json:
        log.emit(payload)
    else:
        log.info(f"topics : {', '.join(profile.primary_topics) or 'none extracted'}")
        log.info(f"methods: {', '.join(profile.methods) or 'none detected'}")
        log.info(f"origin : {', '.join(profile.origin_countries) or 'unknown'}")
        log.info(f"{len(profile.queries)} queries written to {workspace.profile_path}")
        for query in profile.queries:
            log.detail(f"  {query.query_id}: {query.expression}")
        log.warn(
            "Review these before searching. Bad queries mean the right reviewers "
            "never enter the pool, and nothing downstream can recover them.\n"
            f"  Edit {workspace.profile_path} if needed, then:\n"
            f"  academia-referee profile --slug {args.slug} --approve"
        )
    return EXIT_OK


def _load_profile(workspace) -> Profile:
    return Profile.from_dict(workspace.read_json(workspace.profile_path))


# ------------------------------------------------------------------- search


def run_search(args: argparse.Namespace) -> int:
    workspace = open_workspace(args.slug)
    state = workspace.load_state()
    profile = _load_profile(workspace)
    require_approved_queries(args.slug, state, profile)

    # `search_window_years` mirrors the Reviewer Locator's "5 years of
    # publications" when a journal wants it; 0 (shipped) leaves the corpus
    # unbounded. An explicit --year-from always wins.
    window = load_policy(state.journal or profile.journal).retrieval_int("search_window_years", 0)
    year_from = args.year_from or (_now_year() - window + 1 if window > 0 else None)
    outcome = discover.run_search(
        _sources(args.source),
        profile,
        max_pages=args.pages,
        per_page=args.per_page,
        year_from=year_from,
    )

    with _session(args) as conn:
        stored = discover.store_papers(conn, outcome.papers)

    workspace.write_jsonl(
        workspace.search_dir / "papers.jsonl",
        [
            {
                "paper_id": p.paper_id,
                "title": p.title,
                "year": p.year,
                "doi": p.doi,
                "source": p.source,
                "authors": [a.name for a in p.authors],
            }
            for p in outcome.papers
        ],
    )
    workspace.write_json(
        workspace.search_dir / "summary.json",
        {
            "per_query": outcome.per_query,
            "per_source": outcome.per_source,
            "failures": outcome.failures,
            "stored": stored,
        },
    )

    state.mark("search")
    workspace.save_state(state)

    payload = {
        "papers": stored,
        "per_query": outcome.per_query,
        "per_source": outcome.per_source,
        "failures": outcome.failures,
    }
    if args.json:
        log.emit(payload)
    else:
        log.info(f"{stored} unique papers stored")
        for source, count in sorted(outcome.per_source.items()):
            log.info(f"  {source}: {count} papers before cross-source deduplication")
        for key, count in sorted(outcome.per_query.items()):
            log.detail(f"  {key}: {count}")
        for key, reason in outcome.failures.items():
            log.warn(f"  {key}: {reason}")
    return EXIT_OK


# --------------------------------------------------------------- candidates


def run_candidates(args: argparse.Namespace) -> int:
    workspace = open_workspace(args.slug)
    state = workspace.load_state()
    profile = _load_profile(workspace)
    policy = load_policy(state.journal or profile.journal)
    pool = (
        args.pool
        if args.pool is not None
        else policy.retrieval_int("candidate_pool", discover.DEFAULT_CANDIDATE_POOL)
    )
    top_papers = (
        args.top_papers
        if args.top_papers is not None
        else policy.retrieval_int("top_papers", discover.DEFAULT_TOP_PAPERS)
    )

    def harvest(conn, own_works: frozenset[str] = frozenset()):
        scores = discover.relevance(conn, profile, now_year=_now_year(), limit=pool)
        searched = {pid: s for pid, s in scores.items() if pid not in own_works}
        candidates = discover.build_candidates(
            conn, searched, top_papers=top_papers, min_evidence=args.min_evidence
        )
        harvested = [
            {
                "person_id": c.person.person_id,
                "name": c.person.display_name,
                "orcid": c.person.orcid,
                "confidence": c.person.confidence,
                "resolution_method": c.person.resolution_method,
                "harvested": True,
                "evidence": [e.as_dict() for e in c.evidence],
                # The whole relevant record, so a counting rule reads the same
                # basis on a re-run as it did on the run that wrote this.
                "relevant_papers": [e.as_dict() for e in c.relevant_papers],
            }
            for c in candidates
        ]
        # An imported editorial page adds its suggestions here, so a re-run of
        # this stage keeps them rather than silently dropping them.
        return scores, scholarone.merge_candidates(conn, harvested, state.ms_id)

    with _session(args) as conn:
        scores, rows = harvest(conn)
        # Missing evidence must not pass. Anyone who joined without papers of
        # theirs in this corpus has their own works fetched, and the corpus is
        # scored again so they are judged by the same similarity as everybody.
        missing = [row["person_id"] for row in rows if not row["evidence"]]
        fetched = {
            pid: discover.fetch_own_works(conn, person)
            for pid in missing
            if (person := repo.load_person(conn, pid)) is not None
        }
        if own := frozenset(p for ids in fetched.values() for p in ids):
            scores, rows = harvest(conn, own)
        found = discover.evidence_for(conn, scores, missing)
        for row in rows:
            if row["person_id"] in found and not row["evidence"]:
                evidence, relevant = found[row["person_id"]]
                row["evidence"] = [e.as_dict() for e in evidence]
                row["relevant_papers"] = [e.as_dict() for e in relevant]
        evidenced = sum(1 for pid in missing if found.get(pid, ([], []))[1])

    workspace.write_jsonl(workspace.candidate_dir / "candidates.jsonl", rows)
    state.mark("candidates")
    workspace.save_state(state)

    payload = {
        "candidates": len(rows),
        "papers_considered": len(scores),
        "retrieval": {"candidate_pool": pool, "top_papers": top_papers},
        "without_evidence": len(missing),
        "own_works_fetched": sum(1 for n in fetched.values() if n),
        "evidence_from_own_works": evidenced,
    }
    if args.json:
        log.emit(payload)
    else:
        log.info(f"{len(rows)} candidates from {len(scores)} scored papers")
        # An empty pool on a machine whose run_state.json says search is done
        # means the papers are in the workspace file and not in this database.
        # Reported as "0 candidates" alone it reads like a search that found
        # nobody, and the editor concludes the topic has no reviewers.
        if not scores:
            log.warn(
                "no papers in this database to score — the workspace says search "
                "ran, but its results are not here"
            )
            log.warn(f"  run `academia-referee search --slug {args.slug}` on this machine first")
        low = [r for r in rows if r["confidence"] < 0.6]
        if low:
            log.warn(f"{len(low)} candidates resolved by name only — confirm before inviting")
    return EXIT_OK


# ------------------------------------------------------------------ enrich


def _homepage_overrides(values: list[str] | None) -> dict[str, list[str]]:
    """Parse ``--homepage <person_id>=<url>`` pairs.

    The escape hatch for the common case where a candidate has no ORCID URL but
    the editor can see their staff page. Supplying it is always better than
    letting the tool guess.
    """
    overrides: dict[str, list[str]] = {}
    for value in values or []:
        person_id, separator, url = value.partition("=")
        if not separator or not url.strip():
            raise UsageError(f"--homepage expects <person_id>=<url>, got {value!r}")
        overrides.setdefault(person_id.strip(), []).append(url.strip())
    return overrides


def run_enrich(args: argparse.Namespace) -> int:
    workspace = open_workspace(args.slug)
    state = workspace.load_state()
    profile = _load_profile(workspace)
    policy = load_policy(state.journal or profile.journal)
    rows = workspace.read_jsonl(workspace.candidate_dir / "candidates.jsonl")
    # Default is everyone. Affiliations feed the conflict rules and the
    # geography check, and the final ranking is not known until after those,
    # so capping here would silently leave top candidates without an
    # institution. --limit exists for when the user knowingly wants a
    # cheaper partial pass.
    requested_people = set(args.person_id)
    targeted = [row for row in rows if row.get("person_id") in requested_people]
    subset = targeted if requested_people else rows
    subset = subset[: args.limit] if args.limit else subset

    # One fetcher for the whole pass, so its rate limit and per-host circuit
    # breaker apply across candidates rather than resetting for each one.
    close_browser = None
    browser_getter = None
    if not args.no_email and getattr(args, "browser", False):
        from pathlib import Path

        from academia.documents.acquire.download import playwright_page

        profile = Path(args.browser_profile) if args.browser_profile else None
        page, close_browser = playwright_page(profile=profile, browser_channel=args.browser_channel)
        browser_getter = contact_module.BrowserGetter(page)
    fetcher = (
        None
        if args.no_email
        else enrich_module.PageFetcher(
            delay=policy.retrieval_float("page_request_delay", enrich_module.PAGE_REQUEST_DELAY),
            max_bytes=policy.retrieval_int("max_page_bytes", enrich_module.MAX_PAGE_BYTES),
            failure_budget=policy.retrieval_int(
                "host_failure_budget", enrich_module.HOST_FAILURE_BUDGET
            ),
            pdf_front_pages=policy.retrieval_int("pdf_front_pages", contact_module.PDF_FRONT_PAGES),
            fallback_getter=browser_getter,
        )
    )
    email_confidence = {**enrich_module.EMAIL_CONFIDENCE, **policy.email_confidence}
    email_precedence = policy.email_precedence or enrich_module.EMAIL_PRECEDENCE
    max_papers_per_candidate = policy.retrieval_int(
        "max_papers_per_candidate", contact_module.MAX_PAPERS_PER_CANDIDATE
    )
    homepages = _homepage_overrides(args.homepage)
    lookup_attempts = [
        lookup_module.LookupAttempt(
            person_id=person_id,
            urls_selected=urls,
            outcome="found",
        )
        for person_id, urls in homepages.items()
    ]
    supplied_ranks: dict[str, tuple[str, str]] = {}
    supplied_doctorates: dict[str, tuple[str, int | None, int | None, str]] = {}
    supplied_affiliations: dict[str, tuple[str, str, str]] = {}
    if getattr(args, "homepages", None):
        lookups = lookup_module.read_lookups(args.homepages)
        for person_id, urls in lookups.urls.items():
            homepages.setdefault(person_id, []).extend(urls)
        supplied_ranks = lookups.ranks
        supplied_doctorates = lookups.doctorates
        supplied_affiliations = lookups.affiliations
        lookup_attempts.extend(lookups.attempts)
    if lookup_attempts:
        attempt_path = workspace.audit_dir / "lookups.jsonl"
        existing = lookup_module.read_lookup_attempts(attempt_path)
        workspace.write_jsonl(
            attempt_path,
            [attempt.as_dict() for attempt in [*existing, *lookup_attempts]],
        )
    # Co-authors in one field share papers; each landing page is fetched once.
    seen_pages: dict[str, list[str]] = {}

    enriched: list[dict] = []
    with _session(args) as conn:
        if not args.no_email:
            try:
                from datetime import UTC, datetime

                people = [
                    person
                    for row in subset
                    if (person := repo.load_person(conn, row["person_id"])) is not None
                ]
                contact_module.hydrate_recent_publications(
                    conn,
                    people,
                    year_from=datetime.now(UTC).year - 3,
                    limit=max_papers_per_candidate,
                )
                contact_module.hydrate_open_access_pdfs(conn, [row["person_id"] for row in subset])
            except Exception as error:
                log.warn(f"open-access PDF resolution failed: {error}")
        for row in subset:
            person = repo.load_person(conn, row["person_id"])
            if person is None:
                continue
            person = enrich_module.enrich(conn, person)
            if (supplied := supplied_ranks.get(person.person_id)) is not None:
                rank, rank_source = supplied
                repo.set_stated_rank(conn, person.person_id, rank, source_url=rank_source)
                person.stated_rank, person.rank_source = rank, rank_source
            if (doctorate := supplied_doctorates.get(person.person_id)) is not None:
                enrich_module.record_doctorate(conn, person, doctorate)
            if (affiliation := supplied_affiliations.get(person.person_id)) is not None:
                institution, country, source_url = affiliation
                repo.store_institution_for(
                    conn,
                    person.person_id,
                    name=institution,
                    country_code=country,
                    is_current=True,
                    source="agent_lookup",
                    source_url=source_url,
                )
                person = repo.load_person(conn, person.person_id) or person
            contact = (
                enrich_module.Contact() if args.no_email else enrich_module.contact_for(person)
            )
            finding = enrich_module.discover_email(
                conn,
                person,
                contact=contact,
                fetcher=fetcher,
                extra_urls=homepages.get(person.person_id, []),
                seen_pages=seen_pages,
                max_papers_per_candidate=max_papers_per_candidate,
                email_confidence=email_confidence,
                email_precedence=email_precedence,
            )
            enriched.append(
                {
                    "person_id": person.person_id,
                    "name": person.display_name,
                    "country": person.country_code,
                    "institution": (
                        person.current_affiliation.institution if person.current_affiliation else ""
                    ),
                    "education_entries": len(person.education),
                    "position": person.rank,
                    "email": finding.as_dict(),
                }
            )

    if close_browser is not None:
        close_browser()
    enrichment_path = workspace.audit_dir / "enrichment.jsonl"
    if requested_people or args.limit:
        with contextlib.suppress(UsageError):
            enriched = enrich_module.merge_person_rows(
                workspace.read_jsonl(enrichment_path), enriched
            )
    workspace.write_jsonl(enrichment_path, enriched)
    state.mark("enrich")
    workspace.save_state(state)

    with_email = sum(1 for e in enriched if e["email"]["email"])
    with_education = sum(1 for e in enriched if e["education_entries"])
    with_position = sum(1 for e in enriched if e["position"] != "unknown")
    payload = {
        "enriched": len(enriched),
        "with_email": with_email,
        "with_education": with_education,
        "with_position": with_position,
        "retrieval": {
            "max_papers_per_candidate": max_papers_per_candidate,
            "pdf_front_pages": policy.retrieval_int(
                "pdf_front_pages", contact_module.PDF_FRONT_PAGES
            ),
            "page_request_delay": policy.retrieval_float(
                "page_request_delay", enrich_module.PAGE_REQUEST_DELAY
            ),
            "host_failure_budget": policy.retrieval_int(
                "host_failure_budget", enrich_module.HOST_FAILURE_BUDGET
            ),
            "max_page_bytes": policy.retrieval_int("max_page_bytes", enrich_module.MAX_PAGE_BYTES),
            "email_precedence": list(email_precedence),
        },
    }
    if args.json:
        log.emit(payload)
    else:
        log.info(f"enriched {len(enriched)} candidates")
        log.info(f"  public email found : {with_email}")
        log.info(f"  education recorded : {with_education} (ORCID fills this for a minority)")
    return EXIT_OK


# --------------------------------------------------------------------- coi


def run_coi(args: argparse.Namespace) -> int:
    workspace = open_workspace(args.slug)
    state = workspace.load_state()
    profile = _load_profile(workspace)
    if not profile.author_names:
        raise UsageError(
            "no submitting authors are declared, so every conflict rule that "
            "matters would pass vacuously — including the one that stops a "
            "submitting author from reviewing their own paper.\n"
            f"  Add them to {workspace.sanitized_path} under 'authors', then:\n"
            f"  academia-referee profile --slug {args.slug} && "
            f"academia-referee profile --slug {args.slug} --approve"
        )
    policy = load_policy(
        state.journal or profile.journal,
        exclusion_list=[n.strip() for n in (args.exclude or "").split(",") if n.strip()],
    )
    rows = workspace.read_jsonl(workspace.candidate_dir / "candidates.jsonl")

    run_id = state.run_id or stable_id("run", profile.manuscript_id, policy.fingerprint())
    verdicts: list[dict] = []

    with _session(args) as conn:
        # The workspace syncs between machines and the database does not, so a
        # stage marked done in run_state.json may have written its rows into a
        # database that is still on the other machine. The profile on disk
        # holds everything the manuscript row needs, and writing it again is a
        # no-op where it already exists.
        repo.create_manuscript(
            conn,
            ms_id=profile.manuscript_id,
            journal=profile.journal,
            title_hash=profile.title_hash,
            origin_countries=profile.origin_countries,
        )
        repo.create_run(
            conn, run_id=run_id, ms_id=profile.manuscript_id, config_hash=policy.fingerprint()
        )
        context = coi_module.manuscript_context(conn, profile, _now_year())
        manuscript_people = [
            p
            for p in (repo.load_person(conn, pid) for pid in context.author_person_ids)
            if p is not None
        ]
        for row in rows:
            person = repo.load_person(conn, row["person_id"])
            if person is None:
                continue
            verdict = coi_module.evaluate(
                conn, person, context, policy, manuscript_people=manuscript_people
            )
            coi_module.persist(conn, run_id, verdict)
            verdicts.append(
                {
                    "person_id": person.person_id,
                    "name": person.display_name,
                    "status": verdict.status,
                    "findings": [
                        {"rule": f.rule, "status": f.status, "evidence": f.evidence}
                        for f in verdict.findings
                    ],
                }
            )

    workspace.write_jsonl(workspace.audit_dir / "coi.jsonl", verdicts)
    state.run_id = run_id
    state.mark("coi")
    workspace.save_state(state)

    counts = {
        status: sum(1 for v in verdicts if v["status"] == status)
        for status in ("CLEAR", "REVIEW", "BLOCK")
    }
    payload = {"run_id": run_id, "policy": policy.sources, "counts": counts}
    if args.json:
        log.emit(payload)
    else:
        log.info(f"policy: {', '.join(Path(p).name for p in policy.sources)}")
        log.info(f"  clear  : {counts['CLEAR']} (no detected conflict)")
        log.info(f"  review : {counts['REVIEW']}")
        log.info(f"  blocked: {counts['BLOCK']}")
    return EXIT_OK


# ------------------------------------------------------------------ report


def run_report(args: argparse.Namespace) -> int:
    workspace = open_workspace(args.slug)
    state = workspace.load_state()
    profile = _load_profile(workspace)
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
    with _session(args) as conn:
        candidates: list[rank.Candidate] = []
        for row in candidate_rows:
            person = repo.load_person(conn, row["person_id"])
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
                verdict = coi_module.Verdict(person_id=person.person_id)
                for finding in verdict_row["findings"]:
                    verdict.add(
                        coi_module.Finding(finding["rule"], finding["status"], finding["evidence"])
                    )
                candidate.verdict = verdict

            candidate.geo = geo.assess(person, profile.origin_countries, policy)
            candidates.append(
                rank.score_candidate(
                    conn,
                    candidate,
                    profile_topics=profile.primary_topics,
                    profile_methods=profile.methods,
                    policy=policy,
                    now_year=_now_year(),
                )
            )

        all_ordered = rank.rank(candidates)
        ordered = rank.take(all_ordered, args.top)
        emails = {
            pid: enrich_module.EmailFinding(
                email=(row["email"] or {}).get("email") or "",
                source=(row["email"] or {}).get("source") or enrich_module.NOT_FOUND,
                source_url=(row["email"] or {}).get("source_url") or "",
                confidence=(row["email"] or {}).get("confidence") or 0.0,
            )
            for pid, row in email_rows.items()
        }
        # The database is the durable source of verified addresses.  The audit
        # snapshot can be partial after an interrupted or targeted pass, so it
        # must not make already verified contacts disappear from a report.
        for candidate in ordered:
            pid = candidate.person.person_id
            if emails.get(pid, enrich_module.EmailFinding()).email:
                continue
            if stored := repo.emails_of(conn, pid):
                best = stored[0]
                emails[pid] = enrich_module.EmailFinding(
                    email=best["email"],
                    source=best["source"],
                    source_url=best["source_url"] or "",
                    confidence=best["confidence"],
                )
        # Everything else observed for this person, best first. The chosen
        # address is dropped from the list rather than repeated beside itself.
        alternates = {}
        for candidate in ordered:
            pid = candidate.person.person_id
            chosen = emails.get(pid, enrich_module.EmailFinding()).email
            for stored in repo.emails_of(conn, pid):
                if stored["email"] == chosen:
                    continue
                alternates[pid] = enrich_module.EmailFinding(
                    email=stored["email"],
                    source=stored["source"],
                    source_url=stored["source_url"] or "",
                    confidence=stored["confidence"],
                )
                break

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
        rows = report.build_rows(ordered, emails, alternates, signals)
        coverage = report.email_coverage(rows, policy)

        # candidate_scores is the ranking table, and a blocked candidate has no
        # ranking — score_candidate leaves its components empty by design. The
        # block itself is audited in coi_evidence, so nothing is lost here.
        for candidate in ordered:
            if not candidate.blocked:
                repo.record_score(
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
                f"cannot write {deliverable}: it is open in another program. "
                "Close it and re-run `academia-referee report`."
            ) from error
        # Earlier versions left the workbook beside its CSV, where it read as
        # another working file. Two copies of one deliverable is one too many.
        (workspace.shortlist_dir / "contact-list-audit.xlsx").unlink(missing_ok=True)
        all_people = [candidate.person for candidate in all_ordered]
        resolved = {
            person.person_id for person in all_people if repo.emails_of(conn, person.person_id)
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
            log.warn("run `academia-referee enrich` without --limit, then re-run coi and report")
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
                    "address(es). Run `academia-referee contacts`, look the names up, feed them "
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
        raise UsageError(f"run `academia-referee init --slug {args.slug}` before importing a page")
    source = Path(args.html).expanduser()
    if not source.exists():
        raise UsageError(f"file not found: {source}")
    try:
        page = scholarone.parse(source.read_text(encoding="utf-8", errors="replace"))
    except scholarone.NotAnAssignPage as error:
        raise UsageError(str(error)) from error

    candidates_path = workspace.candidate_dir / "candidates.jsonl"
    rows = workspace.read_jsonl(candidates_path) if candidates_path.exists() else []
    with _session(args) as conn:
        result = scholarone.store_page(conn, page, state.ms_id, candidate_rows=rows)
        if candidates_path.exists():
            merged = scholarone.merge_candidates(conn, rows, state.ms_id)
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
            log.info("  `academia-referee candidates` will add the Locator people to the pool")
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
    ms_id = state.ms_id or _load_profile(workspace).manuscript_id

    def tri(value: str) -> bool | None:
        return None if not value else value == "yes"

    with _session(args) as conn:
        person = repo.load_person(conn, args.person)
        if person is None:
            raise UsageError(
                f"no candidate '{args.person}' in the store. Use the person_id "
                f"column from {workspace.shortlist_dir / 'shortlist.csv'}."
            )
        repo.record_invitation(
            conn,
            args.person,
            ms_id,
            invited_at=args.invited_at or datetime.now().date().isoformat(),
            responded=tri(args.responded),
            accepted=tri(args.accepted),
            note=args.note,
        )
        history = repo.invitation_history(conn, args.person)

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


def run_facts(args: argparse.Namespace) -> int:
    """Merge every device's shared facts, then publish this device's."""
    directory = Path(args.dir).expanduser() if args.dir else paths.export_facts_dir()
    if directory is None:
        raise UsageError(
            "no facts folder: set ACADEMIA_FACTS_DIR, or run this from inside "
            "the data root with ACADEMIA_FACTS_SYNC=1, or pass --dir"
        )
    with db.session() as conn:
        result = facts.exchange(
            conn, directory, publish=not args.import_only, merge=not args.export_only
        )
    exported, imported, skipped = result.exported, result.imported, result.skipped

    payload = {
        "directory": str(directory),
        "device": paths.device_id(),
        "exported": exported,
        "imported": imported,
        "skipped": skipped,
        "shared_location": bool(environment.text(paths.ENV_FACTS_DIR)),
    }
    if args.json:
        log.emit(payload)
    else:
        log.info(f"facts folder: {directory}  (device '{paths.device_id()}')")
        if imported:
            log.info(
                f"  merged in : {sum(imported.values())} fact(s) from the folder "
                f"(every device including this one — that is what rebuilds a lost store)"
            )
        if exported:
            log.info(f"  published : {sum(exported.values())} fact(s)")
        if skipped:
            log.info(f"  skipped   : {skipped} record(s) whose person could not be identified")
        log.detail(
            "whether these travel depends on whether that folder is synced — "
            "the tool cannot tell, and does not choose it. ACADEMIA_FACTS_DIR "
            "overrides the location; ACADEMIA_FACTS_SYNC=0 stops writing it."
        )
    return EXIT_OK


def run_status(args: argparse.Namespace) -> int:
    from academia.referee.workspace import list_workspaces

    if not args.slug:
        slugs = list_workspaces()
        if args.json:
            log.emit({"workspaces": slugs})
        else:
            for slug in slugs:
                log.info(f"  {slug}")
            if not slugs:
                log.info("no workspaces yet")
        return EXIT_OK

    workspace = open_workspace(args.slug)
    state = workspace.load_state()
    if args.json:
        log.emit({**state.to_dict(), "next_stage": state.next_stage()})
    else:
        for stage, status in state.stages.items():
            log.info(f"  {stage:<12} {status}")
        next_stage = state.next_stage()
        if next_stage == "complete":
            log.info("pipeline complete")
        else:
            log.info(f"next: academia-referee {next_stage} --slug {state.slug}")
    return EXIT_OK


# ----------------------------------------------------------------- contacts


def run_contacts(args: argparse.Namespace) -> int:
    """List candidates still without an address, ready to be looked up.

    The pipeline reaches roughly a fifth of them from structured sources; the
    rest need a search, which is the orchestrating agent's job rather than the
    CLI's. Feed the answers back with `enrich --homepages`.
    """
    workspace = open_workspace(args.slug)
    rows = workspace.read_jsonl(workspace.candidate_dir / "candidates.jsonl")

    with _session(args) as conn:
        people = []
        resolved: set[str] = set()
        for row in rows:
            person = repo.load_person(conn, row["person_id"])
            if person is None:
                continue
            people.append(person)
            if repo.emails_of(conn, person.person_id):
                resolved.add(person.person_id)
        items = lookup_module.lookup_worklist(people, resolved=resolved)

    items, summary = lookup_module.annotate_lookup_status(
        items,
        lookup_module.read_lookup_attempts(workspace.audit_dir / "lookups.jsonl"),
        total=len(people),
    )
    payload = {**summary, "candidates": items}
    if args.json:
        log.emit(payload)
    else:
        log.info(
            f"{summary['resolved']} of {len(people)} candidates have all requested public fields"
        )
        if summary["never_searched"]:
            log.info(f"{summary['never_searched']} candidates have never been searched")
        for item in items:
            log.info(f"  {item['person_id']}  {item['name']} — {item['institution'] or 'unknown'}")
        log.info(
            f"Look these up, then: academia-referee enrich --slug {args.slug} --homepages <file.json>"
        )
    return EXIT_OK
