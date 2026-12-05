"""Referee stages that vet candidates: enrich (contacts, records) and coi."""

from __future__ import annotations

import argparse
import contextlib
from pathlib import Path

from academia.cli.referee import common
from academia.core import log
from academia.core.errors import EXIT_OK, UsageError
from academia.core.models import stable_id
from academia.referee import coi as coi_module
from academia.referee import contact as contact_module
from academia.referee import email_discovery
from academia.referee import emails as email_module
from academia.referee import enrich as enrich_module
from academia.referee import lookups as lookup_module
from academia.referee.policy import load_policy
from academia.referee.workspace import open_workspace
from academia.store import manuscript_store, profile_store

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
            raise UsageError(
                f"malformed --homepage value {value!r}",
                remedy="write it as --homepage <person_id>=<url>",
            )
        overrides.setdefault(person_id.strip(), []).append(url.strip())
    return overrides


def run_enrich(args: argparse.Namespace) -> int:
    workspace = open_workspace(args.slug)
    state = workspace.load_state()
    profile = common.load_profile(workspace)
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
        else email_discovery.PageFetcher(
            delay=policy.retrieval_float("page_request_delay", email_discovery.PAGE_REQUEST_DELAY),
            max_bytes=policy.retrieval_int("max_page_bytes", email_discovery.MAX_PAGE_BYTES),
            failure_budget=policy.retrieval_int(
                "host_failure_budget", email_discovery.HOST_FAILURE_BUDGET
            ),
            pdf_front_pages=policy.retrieval_int("pdf_front_pages", contact_module.PDF_FRONT_PAGES),
            fallback_getter=browser_getter,
        )
    )
    email_confidence = {**email_module.EMAIL_CONFIDENCE, **policy.email_confidence}
    email_precedence = policy.email_precedence or email_module.EMAIL_PRECEDENCE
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
    with common.session(args) as conn:
        if not args.no_email:
            try:
                from datetime import UTC, datetime

                people = [
                    person
                    for row in subset
                    if (person := profile_store.load_person(conn, row["person_id"])) is not None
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
            person = profile_store.load_person(conn, row["person_id"])
            if person is None:
                continue
            person = enrich_module.enrich(conn, person)
            if (supplied := supplied_ranks.get(person.person_id)) is not None:
                rank, rank_source = supplied
                profile_store.set_stated_rank(conn, person.person_id, rank, source_url=rank_source)
                person.stated_rank, person.rank_source = rank, rank_source
            if (doctorate := supplied_doctorates.get(person.person_id)) is not None:
                enrich_module.record_doctorate(conn, person, doctorate)
            if (affiliation := supplied_affiliations.get(person.person_id)) is not None:
                institution, country, source_url = affiliation
                profile_store.store_institution_for(
                    conn,
                    person.person_id,
                    name=institution,
                    country_code=country,
                    is_current=True,
                    source="agent_lookup",
                    source_url=source_url,
                )
                person = profile_store.load_person(conn, person.person_id) or person
            contact = (
                enrich_module.Contact() if args.no_email else enrich_module.contact_for(person)
            )
            finding = email_discovery.discover_email(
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
                "page_request_delay", email_discovery.PAGE_REQUEST_DELAY
            ),
            "host_failure_budget": policy.retrieval_int(
                "host_failure_budget", email_discovery.HOST_FAILURE_BUDGET
            ),
            "max_page_bytes": policy.retrieval_int(
                "max_page_bytes", email_discovery.MAX_PAGE_BYTES
            ),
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
    profile = common.load_profile(workspace)
    if not profile.author_names:
        raise UsageError(
            "no submitting authors are declared, so every conflict rule that "
            "matters would pass vacuously — including the one that stops a "
            "submitting author from reviewing their own paper",
            remedy=f"add them to {workspace.sanitized_path} under 'authors', then run "
            f"`academia referee profile --slug {args.slug}` and "
            f"`academia referee profile --slug {args.slug} --approve`",
        )
    policy = load_policy(
        state.journal or profile.journal,
        exclusion_list=[n.strip() for n in (args.exclude or "").split(",") if n.strip()],
    )
    rows = workspace.read_jsonl(workspace.candidate_dir / "candidates.jsonl")

    run_id = state.run_id or stable_id("run", profile.manuscript_id, policy.fingerprint())
    verdicts: list[dict] = []

    with common.session(args) as conn:
        # The workspace syncs between machines and the database does not, so a
        # stage marked done in run_state.json may have written its rows into a
        # database that is still on the other machine. The profile on disk
        # holds everything the manuscript row needs, and writing it again is a
        # no-op where it already exists.
        manuscript_store.create_manuscript(
            conn,
            ms_id=profile.manuscript_id,
            journal=profile.journal,
            title_hash=profile.title_hash,
            origin_countries=profile.origin_countries,
        )
        manuscript_store.create_run(
            conn, run_id=run_id, ms_id=profile.manuscript_id, config_hash=policy.fingerprint()
        )
        context = coi_module.manuscript_context(conn, profile, common.now_year())
        manuscript_people = [
            p
            for p in (profile_store.load_person(conn, pid) for pid in context.author_person_ids)
            if p is not None
        ]
        for row in rows:
            person = profile_store.load_person(conn, row["person_id"])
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
