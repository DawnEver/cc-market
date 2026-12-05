"""Referee stages that find candidates: init, profile, search, candidates."""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

from academia.cli.referee import common
from academia.core import log
from academia.core.errors import EXIT_OK, UsageError
from academia.core.models import stable_id
from academia.core.text import title_hash
from academia.documents.manuscript import Sanitized, parse_author_spec
from academia.referee import discover, scholarone_import
from academia.referee.policy import load_policy
from academia.referee.profile import (
    build_profile,
    ingest_pdf,
    load_sanitized,
    queries_fingerprint,
    require_approved_queries,
    write_sanitized,
)
from academia.referee.workspace import find_workspace_for, open_workspace, slugify
from academia.store import manuscript_store, profile_store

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
            raise UsageError(f"file not found: {pdf}", remedy="check the manuscript PDF path")
        slug = slugify(args.slug or pdf.stem)
    else:
        if not args.title:
            raise UsageError(
                "no manuscript given", remedy="pass a PDF path, or --title with --abstract"
            )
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
            year=args.year or common.now_year(),
            authors=parse_author_spec(args.authors),
        )

    if args.journal:
        sanitized.journal = args.journal
    # A PDF carries no submission year, and a year of 0 would widen the
    # co-authorship window to everything ever published.
    sanitized.year = args.year or sanitized.year or common.now_year()
    if declared := parse_author_spec(getattr(args, "authors", None)):
        sanitized.authors = declared

    # One manuscript, one workspace. Two would mean two candidate pools and two
    # shortlists that can disagree, with nothing to say which is current.
    if existing := find_workspace_for(title_hash(sanitized.title), excluding=slug):
        raise UsageError(
            f"this manuscript already has a workspace: {existing}",
            remedy=f"continue it with `academia referee status --slug {existing}`, or remove that "
            "workspace first if you meant to start over",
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
        "next": "academia referee profile --slug " + slug,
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
        profile = common.load_profile(workspace)
        state.approved_queries = queries_fingerprint(profile.queries)
        state.mark("profile")
        workspace.save_state(state)
        payload = {
            "approved": len(profile.queries),
            "fingerprint": state.approved_queries,
            "next": f"academia referee search --slug {args.slug}",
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

    with common.session(args) as conn:
        manuscript_store.create_manuscript(
            conn,
            ms_id=profile.manuscript_id,
            journal=profile.journal,
            title_hash=profile.title_hash,
            origin_countries=profile.origin_countries,
        )
        for author in sanitized.authors:
            manuscript_store.add_manuscript_author(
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
            f"  academia referee profile --slug {args.slug} --approve"
        )
    return EXIT_OK


# ------------------------------------------------------------------- search


def run_search(args: argparse.Namespace) -> int:
    workspace = open_workspace(args.slug)
    state = workspace.load_state()
    profile = common.load_profile(workspace)
    require_approved_queries(args.slug, state, profile)

    # `search_window_years` mirrors the Reviewer Locator's "5 years of
    # publications" when a journal wants it; 0 (shipped) leaves the corpus
    # unbounded. An explicit --year-from always wins.
    window = load_policy(state.journal or profile.journal).retrieval_int("search_window_years", 0)
    year_from = args.year_from or (common.now_year() - window + 1 if window > 0 else None)
    outcome = discover.search_profile(
        common.sources(args.source),
        profile,
        max_pages=args.pages,
        per_page=args.per_page,
        year_from=year_from,
    )

    with common.session(args) as conn:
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
    profile = common.load_profile(workspace)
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
        scores = discover.relevance(conn, profile, now_year=common.now_year(), limit=pool)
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
        return scores, scholarone_import.merge_candidates(conn, harvested, state.ms_id)

    with common.session(args) as conn:
        scores, rows = harvest(conn)
        # Missing evidence must not pass. Anyone who joined without papers of
        # theirs in this corpus has their own works fetched, and the corpus is
        # scored again so they are judged by the same similarity as everybody.
        missing = [row["person_id"] for row in rows if not row["evidence"]]
        fetched = {
            pid: discover.fetch_own_works(conn, person)
            for pid in missing
            if (person := profile_store.load_person(conn, pid)) is not None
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
            log.warn(f"  run `academia referee search --slug {args.slug}` on this machine first")
        low = [r for r in rows if r["confidence"] < 0.6]
        if low:
            log.warn(f"{len(low)} candidates resolved by name only — confirm before inviting")
    return EXIT_OK
