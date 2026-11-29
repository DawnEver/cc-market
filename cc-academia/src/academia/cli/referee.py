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

from academia.core import environment, log, paths
from academia.core.errors import EXIT_OK, UsageError
from academia.core.models import stable_id
from academia.core.text import title_hash
from academia.documents.manuscript import Sanitized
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
    write_sanitized,
)
from academia.referee.workspace import find_workspace_for, open_workspace, slugify
from academia.store import db
from academia.store import repository as repo


def _now_year() -> int:
    return datetime.now().year


@contextlib.contextmanager
def store(*, sync: bool = True):
    """A database session that carries the portable facts in and out.

    The store is a cache and stays on local disk; the handful of facts nobody
    can re-derive — invitations, verified ranks, addresses, affiliations and
    doctorate years — live as text in a synced folder. Every command therefore
    starts by merging what other machines learned and ends by publishing what
    this one learned, which is what makes "the second manuscript is cheaper"
    true across devices rather than only across runs on one.

    Sync failures are reported and swallowed: a syncing folder that is briefly
    unavailable must not take the pipeline down with it.
    """
    from academia.store import facts

    directory = paths.export_facts_dir() if sync else None
    if sync and paths.facts_sync_enabled() and directory is None:
        log.warn(
            "ACADEMIA_FACTS_SYNC is on but no data root was found above this "
            "directory — facts are staying in the local store. Set "
            "ACADEMIA_FACTS_DIR to say where they belong."
        )
    enabled = directory is not None
    with db.session() as conn:
        if enabled:
            try:
                imported, skipped = facts.import_(conn, directory)
                if total := sum(imported.values()):
                    log.detail(f"facts: merged {total} from {directory}")
                if skipped:
                    log.detail(f"facts: skipped {skipped} unidentifiable record(s)")
            except OSError as error:
                log.warn(f"could not read shared facts: {error}")
        yield conn
        if enabled:
            try:
                facts.export(conn, directory)
            except OSError as error:
                log.warn(f"could not publish facts: {error}")


def _sources(names: list[str] | None):
    from academia.sources import get_source

    chosen = names or ["openalex", "ieee", "semantic_scholar"]
    return [get_source(name) for name in chosen]


# --------------------------------------------------------------------- init


def _parse_authors(value: str | None):
    """Parse ``--authors "Name|Institution|CC; Other Name"``.

    Only the name is required. Conflict screening uses these for exclusion
    alone; they never influence who is recommended.
    """
    from academia.core.geo import origin_countries_from
    from academia.documents.manuscript import ManuscriptAuthor

    authors = []
    for entry in (value or "").split(";"):
        parts = [p.strip() for p in entry.split("|")]
        if not parts or not parts[0]:
            continue
        author = ManuscriptAuthor(
            name=parts[0],
            affiliation=parts[1] if len(parts) > 1 else "",
            country=parts[2].upper() if len(parts) > 2 else "",
        )
        if not author.country and author.affiliation:
            countries = origin_countries_from([author.affiliation], [])
            author.country = countries[0] if countries else ""
        authors.append(author)
    return authors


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
            authors=_parse_authors(args.authors),
        )

    if args.journal:
        sanitized.journal = args.journal
    # A PDF carries no submission year, and a year of 0 would widen the
    # co-authorship window to everything ever published.
    sanitized.year = args.year or sanitized.year or _now_year()
    if declared := _parse_authors(getattr(args, "authors", None)):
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

    with store(sync=not getattr(args, "no_facts_sync", False)) as conn:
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


def _require_approved_queries(slug: str, state, profile: Profile) -> None:
    """Refuse to search until a human has read the queries.

    This is the highest-leverage step in the workflow and the only one whose
    mistakes are unrecoverable: a query set that misses a subfield produces a
    shortlist that looks complete and is not. The approval is bound to a
    fingerprint of the queries, so editing them afterwards re-arms the gate
    rather than inheriting an approval of something else.
    """
    current = queries_fingerprint(profile.queries)
    if not state.approved_queries:
        raise UsageError(
            f"the search queries have not been reviewed.\n"
            f"  Read {slug}'s 1-manuscript/paper_profile.json, edit if needed, then:\n"
            f"  academia-referee profile --slug {slug} --approve"
        )
    if state.approved_queries != current:
        raise UsageError(
            f"the queries have changed since they were approved.\n"
            f"  Re-read them, then: academia-referee profile --slug {slug} --approve"
        )


def _load_profile(workspace) -> Profile:
    return Profile.from_dict(workspace.read_json(workspace.profile_path))


# ------------------------------------------------------------------- search


def run_search(args: argparse.Namespace) -> int:
    workspace = open_workspace(args.slug)
    state = workspace.load_state()
    profile = _load_profile(workspace)
    _require_approved_queries(args.slug, state, profile)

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

    with store(sync=not getattr(args, "no_facts_sync", False)) as conn:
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

    with store(sync=not getattr(args, "no_facts_sync", False)) as conn:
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


def _merge_person_rows(existing: list[dict], updates: list[dict]) -> list[dict]:
    """Replace only the people present in a targeted enrichment pass."""
    by_person = {row["person_id"]: row for row in existing}
    by_person.update({row["person_id"]: row for row in updates})
    return list(by_person.values())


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
    with store(sync=not getattr(args, "no_facts_sync", False)) as conn:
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
                _record_doctorate(conn, person, doctorate)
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
            enriched = _merge_person_rows(workspace.read_jsonl(enrichment_path), enriched)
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


def _context(conn, profile: Profile) -> coi_module.ManuscriptContext:
    """Assemble what the rules need, including who the authors actually are.

    Resolution has to happen here rather than at ``profile`` time: the corpus
    that contains the authors has not been fetched yet when the profile is
    built. Identified authors are written back so a re-run and the dossiers
    agree on them.
    """
    author_rows = repo.manuscript_authors(conn, profile.manuscript_id)
    names = [r["name"] for r in author_rows] or profile.author_names
    orcids = dict(zip(profile.author_names, profile.author_orcids, strict=False))
    recorded = [r["person_id"] for r in author_rows if r["person_id"]]

    identities = coi_module.identify_authors(conn, [(name, orcids.get(name, "")) for name in names])
    certain = [i.person_id for i in identities if i.certain]
    possible = [i.person_id for i in identities if not i.certain]
    for identity in identities:
        if identity.certain:
            repo.add_manuscript_author(
                conn,
                profile.manuscript_id,
                name=identity.name,
                person_id=identity.person_id,
            )

    return coi_module.ManuscriptContext(
        ms_id=profile.manuscript_id,
        author_names=names,
        author_person_ids=list(dict.fromkeys(recorded + certain)),
        possible_author_person_ids=possible,
        author_institutions=[r["affiliation"] for r in author_rows if r["affiliation"]]
        or profile.author_institutions,
        author_countries=profile.origin_countries,
        referenced_paper_ids=[],
        year=profile.year or _now_year(),
    )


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

    with store(sync=not getattr(args, "no_facts_sync", False)) as conn:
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
        context = _context(conn, profile)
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


def _evidence(payload: dict) -> rank.Evidence:
    return rank.Evidence(
        paper_id=payload["paper_id"],
        title=payload["title"],
        year=payload["year"],
        position=payload["position"],
        position_weight=payload["position_weight"],
        similarity=payload["similarity"],
        url=payload.get("url", ""),
        doi=payload.get("doi", ""),
        venue=payload.get("venue", ""),
        venue_type=payload.get("venue_type", ""),
    )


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
    with store(sync=not getattr(args, "no_facts_sync", False)) as conn:
        candidates: list[rank.Candidate] = []
        for row in candidate_rows:
            person = repo.load_person(conn, row["person_id"])
            if person is None:
                continue
            candidate = rank.Candidate(person=person)
            candidate.evidence = [_evidence(e) for e in row["evidence"]]
            # Written since the relevant record became a separate field; an
            # older workspace falls back to its evidence rather than reporting
            # an empty record, which a counting rule would read as a failure.
            candidate.relevant_papers = [
                _evidence(e) for e in row.get("relevant_papers") or row["evidence"]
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
    with store(sync=not getattr(args, "no_facts_sync", False)) as conn:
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

    with store(sync=not getattr(args, "no_facts_sync", False)) as conn:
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


def _record_doctorate(conn, person, supplied: tuple[str, int | None, int | None, str]) -> None:
    """Store doctorate years read off a bio, with the page that stated them.

    The doctoral-year floor can only be applied to someone whose enrolment year
    is known, and ORCID states one for a minority of candidates. An author
    biography in a published paper usually does — so this is the field that
    makes that rule work at all, and like every other claim it travels with its
    source URL.
    """
    from academia.core.models import Education, Institution

    institution, year_from, year_to, source_url = supplied
    # Not defaulted to where they work now: a doctorate is rarely from the same
    # place, and inheriting the current affiliation writes a false alma mater
    # into the record — visible in the shared facts as "PhD, Beihang" for
    # somebody whose only link to Beihang was a mis-parsed author index.
    name = institution or "institution unknown"
    built = Institution.build(name=name)
    repo.upsert_institution(conn, built)
    repo.record_education(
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


def run_facts(args: argparse.Namespace) -> int:
    """Merge every device's shared facts, then publish this device's."""
    from academia.store import facts as facts_module

    directory = Path(args.dir).expanduser() if args.dir else paths.export_facts_dir()
    if directory is None:
        raise UsageError(
            "no facts folder: set ACADEMIA_FACTS_DIR, or run this from inside "
            "the data root with ACADEMIA_FACTS_SYNC=1, or pass --dir"
        )
    with db.session() as conn:
        if args.export_only:
            exported, imported, skipped = facts_module.export(conn, directory), {}, 0
        elif args.import_only:
            imported, skipped = facts_module.import_(conn, directory)
            exported = {}
        else:
            report = facts_module.sync(conn, directory)
            exported, imported, skipped = report.exported, report.imported, report.skipped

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

    with store(sync=not getattr(args, "no_facts_sync", False)) as conn:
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
