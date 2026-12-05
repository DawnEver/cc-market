"""``academia read``: the literature-review pipeline's commands (argument parsing and printing only)."""

from __future__ import annotations

import argparse
from pathlib import Path

from academia.cli.common import add_command, add_task, report
from academia.core import environment, log
from academia.core.errors import EXIT_SOURCE, UsageError
from academia.documents.acquire.options import (
    COMPLETION_MODES,
    DEFAULT_BROWSER_CHANNEL,
    DEFAULT_NETWORK_MODE,
    SUPPORTED_BROWSER_CHANNELS,
    SUPPORTED_NETWORK_MODES,
)
from academia.read.screen import DEFAULT_PACKET_SIZE, import_agent_screening
from academia.read.search import run_dedupe_rank, run_probe
from academia.read.workspace import create_workspace, topic_dir
from academia.sources import get_source

# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------


def register(sub) -> None:
    commands = add_task(
        sub,
        "read",
        help="Systematic literature review: init -> search -> import-screening -> "
        "acquire -> ingest, then read / synthesize / export / stats / zotero-*.",
    )

    # === Pipeline: init ===
    p = add_command(commands, "init", _handle_init, help="Create a new workspace for a topic.")
    p.add_argument("topic", help="Topic name or slug.")
    p.add_argument(
        "--language",
        default="en",
        help='Output language for human-readable artifacts (BCP 47, e.g. "zh-CN"; default: en).',
    )

    # === Pipeline: search ===
    p = add_command(
        commands,
        "search",
        _handle_search,
        help="End-to-end: queries -> probe -> search -> dedupe -> screening packet.",
    )
    p.add_argument("--topic", required=True, help="Topic slug (ongoing/<slug>).")
    p.add_argument(
        "--provider",
        action="append",
        help="Literature source provider (repeatable; default: all from workspace.toml).",
    )
    p.add_argument("--max-pages", type=int, default=5, help="Pages per query (1-100).")
    p.add_argument("--rows-per-page", type=int, default=25, help="Records per page (1-100).")
    p.add_argument(
        "--delay",
        type=float,
        default=None,
        help="Minimum seconds between requests to each provider (default: the provider's own).",
    )
    p.add_argument(
        "--packet-size",
        type=int,
        default=DEFAULT_PACKET_SIZE,
        help=f"Candidates per screening packet (default: {DEFAULT_PACKET_SIZE}).",
    )
    p.add_argument(
        "--probe-only", action="store_true", help="Stop after probe for query adjustment."
    )
    p.add_argument(
        "--skip-probe", action="store_true", help="Skip probe, go straight to full search."
    )

    # === Pipeline: acquire ===
    p = add_command(
        commands,
        "acquire",
        _handle_acquire,
        help="End-to-end: queue -> auth -> download -> match -> manifest.",
    )
    p.add_argument("--topic", required=True, help="Topic slug.")
    p.add_argument("--profile", help="Browser profile path for authenticated download.")
    p.add_argument(
        "--browser-channel",
        choices=["chrome", "chromium"],
        default="chrome",
        help="Browser to use (default: chrome for real Chrome with cookies).",
    )
    p.add_argument(
        "--candidate-id", action="append", help="Approve specific candidate (repeatable)."
    )
    p.add_argument("--approved-by", default="user")
    p.add_argument("--queue-only", action="store_true", help="Only build the download queue.")
    p.add_argument(
        "--limit", type=int, default=None, help="Max PDFs to download this run (default: 20)."
    )
    p.add_argument(
        "--no-resolve-oa", action="store_true", help="Skip DOI->open-access mirror lookup."
    )
    p.add_argument(
        "--http-only",
        action="store_true",
        help="HTTP-only mode: skip browser transports entirely. Publisher URLs will fail but are logged for manual retrieval.",
    )
    p.add_argument(
        "--rebuild-queue",
        action="store_true",
        help="Force rebuild the download queue from screening (even if it already exists).",
    )
    p.add_argument(
        "--dry-run", action="store_true", help="Print the source plan per paper; download nothing."
    )

    # === Pipeline: ingest ===
    p = add_command(
        commands, "ingest", _handle_ingest, help="On-demand PDF decomposition with cache reuse."
    )
    p.add_argument("--topic", required=True, help="Topic slug.")
    p.add_argument(
        "--paper", action="append", dest="paper_ids", help="Specific candidate ID (repeatable)."
    )
    p.add_argument(
        "--dry-run", action="store_true", help="Show what would be decomposed without doing it."
    )

    # === Agent support: packets ===
    p = add_command(
        commands,
        "packets",
        _handle_packets,
        help="Re-split the ranked candidates into screening packets (no search).",
    )
    p.add_argument("--topic", required=True, help="Topic slug.")
    p.add_argument(
        "--size",
        type=int,
        default=DEFAULT_PACKET_SIZE,
        help=f"Candidates per packet (default: {DEFAULT_PACKET_SIZE}).",
    )

    # === Agent support: import-screening ===
    p = add_command(
        commands,
        "import-screening",
        _handle_import_screening,
        help="Validate and merge agent-authored screening batches.",
    )
    p.add_argument("--topic", required=True, help="Topic slug.")
    p.add_argument(
        "--batch", action="append", required=True, help="Path to batch result JSONL (repeatable)."
    )

    # === Post-acquisition: read ===
    p = add_command(
        commands, "read", _handle_read, help="Deep-read a paper with optional domain lens."
    )
    p.add_argument("--topic", required=True, help="Topic slug.")
    p.add_argument("--paper", required=True, help="Candidate ID to read.")
    p.add_argument("--lens", help="Domain lens name (e.g. power_electronics).")
    p.add_argument("--model", help="Model override for AI reading.")

    # === Post-acquisition: synthesize ===
    p = add_command(
        commands, "synthesize", _handle_synthesize, help="Cross-paper synthesis from reading cards."
    )
    p.add_argument("--topic", required=True, help="Topic slug.")
    p.add_argument(
        "--paper", action="append", dest="paper_ids", help="Specific candidate IDs (repeatable)."
    )
    p.add_argument("--model", help="Model override.")

    # === Post-acquisition: export ===
    p = add_command(
        commands, "export", _handle_export, help="Export paper cards to various formats."
    )
    p.add_argument("--topic", required=True, help="Topic slug.")
    p.add_argument("--format", default="markdown", choices=["markdown", "csv", "bibtex", "json"])
    p.add_argument(
        "--paper", action="append", dest="paper_ids", help="Specific candidate IDs (repeatable)."
    )

    # === Post-acquisition: stats ===
    p = add_command(commands, "stats", _handle_stats, help="Summary statistics for the review.")
    p.add_argument("--topic", required=True, help="Topic slug.")
    p.add_argument("--plots", action="store_true", help="Generate matplotlib plots.")

    # === Zotero: sync ===
    p = add_command(
        commands,
        "zotero-sync",
        _handle_zotero_sync,
        help="Batch sync papers to Zotero with registry maintenance.",
    )
    p.add_argument("--topic", required=True, help="Topic slug.")
    p.add_argument(
        "--collection", help="Override Zotero collection name (default: workspace slug)."
    )
    p.add_argument("--force", action="store_true", help="Re-sync even if already in registry.")

    # === Zotero: status ===
    p = add_command(
        commands,
        "zotero-status",
        _handle_zotero_status,
        help="Show Zotero registry state for a workspace.",
    )
    p.add_argument("--topic", required=True, help="Topic slug.")

    # === Zotero: import workspace PDFs ===
    p = add_command(
        commands,
        "zotero-import",
        _handle_zotero_import,
        help="Import workspace PDFs into the configured Zotero collection (DOI-deduped, registry-updated).",
    )
    p.add_argument("--topic", required=True, help="Topic slug.")
    p.add_argument(
        "--candidate-id",
        action="append",
        help="Import only this candidate's PDF (repeatable). Default: all workspace PDFs.",
    )
    p.add_argument("--dry-run", action="store_true", help="Show the dedupe/import plan only.")
    p.add_argument("--force", action="store_true", help="Re-import even if in the registry.")

    # === Zotero: maintenance ===
    p = add_command(
        commands,
        "zotero-maintain",
        _handle_zotero_maintain,
        help="Enrich bare items (document/filename titles) and mirror PDFs into local storage.",
    )
    p.add_argument(
        "--topic", required=True, help="Topic slug (scopes to the workspace collection)."
    )
    p.add_argument(
        "--collection", help="Override Zotero collection name (default: workspace.toml)."
    )
    p.add_argument(
        "--all",
        dest="whole_library",
        action="store_true",
        help="Widen scope from registry items to the whole configured collection.",
    )
    p.add_argument("--dry-run", action="store_true", help="Plan only; no writes.")

    # === Utility: login ===
    p = add_command(
        commands,
        "login",
        _handle_login,
        help="Open a publisher site in a browser for authentication.",
    )
    p.add_argument("--profile", default="ieee", help="Browser profile name.")
    p.add_argument("--url", default="https://ieeexplore.ieee.org/")
    p.add_argument(
        "--browser-channel",
        choices=sorted(SUPPORTED_BROWSER_CHANNELS),
        default=DEFAULT_BROWSER_CHANNEL,
    )
    p.add_argument("--completion", choices=sorted(COMPLETION_MODES), default="browser-close")
    p.add_argument(
        "--network-mode", choices=sorted(SUPPORTED_NETWORK_MODES), default=DEFAULT_NETWORK_MODE
    )

    # === Utility: repair ===
    p = add_command(
        commands,
        "repair",
        _handle_repair,
        help="Migrate files from earlier versions once, then rebuild pipeline state "
        "(ledger, manifest, queue) from the files on disk.",
    )
    p.add_argument("--topic", required=True, help="Topic slug.")
    p.add_argument(
        "--dry-run", action="store_true", help="Report what would be done without making changes."
    )

    # === Single stages: probe one provider, dedupe-rank existing candidates ===
    p = add_command(
        commands,
        "probe",
        _handle_probe,
        help="Probe a query file against one provider (one search stage on its own).",
    )
    p.add_argument("--queries", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--provider", default="openalex")
    p.add_argument("--query-id")

    p = add_command(
        commands,
        "dedupe-rank",
        _handle_dedupe_rank,
        help="Deduplicate and rank candidate JSONL files (one search stage on its own).",
    )
    p.add_argument("--input", required=True, action="append")
    p.add_argument("--out", required=True)


def _zotero_credentials(required: bool = True) -> tuple[str, str, str]:
    """(api_key, library_id, library_type) from the environment; UsageError when *required* and unset."""
    api_key = environment.text("ZOTERO_API_KEY")
    library_id = environment.text("ZOTERO_LIBRARY_ID")
    if required and (not api_key or not library_id):
        raise UsageError(
            "ZOTERO_API_KEY / ZOTERO_LIBRARY_ID not set",
            remedy="set both in the research tree's .env (zotero.org/settings/keys)",
        )
    return api_key, library_id, environment.text("ZOTERO_LIBRARY_TYPE", "user")


def _collection_not_found(name: str) -> UsageError:
    return UsageError(
        f"Zotero collection not found: {name!r}",
        remedy="create it in Zotero, or name another with --collection (or [zotero] in workspace.toml)",
    )


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------


def _handle_init(args: argparse.Namespace) -> int:
    """Create workspace directory and workspace.toml."""
    ws_dir, created = create_workspace(args.topic, language=args.language)
    state = "Created workspace" if created else "Workspace already exists"
    report(
        args,
        {"topic": args.topic, "workspace": str(ws_dir), "created": created},
        f"{state} for {args.topic!r}: {ws_dir}",
    )
    return 0


def _handle_search(args: argparse.Namespace) -> int:
    from academia.read.workflow_search import run_search_phase

    result = run_search_phase(
        topic_dir(args.topic),
        provider=args.provider,
        max_pages=args.max_pages,
        rows_per_page=args.rows_per_page,
        delay_seconds=args.delay,
        probe_only=args.probe_only,
        skip_probe=args.skip_probe,
        packet_size=args.packet_size,
    )
    if not args.json:
        for f in result["failures"]:
            log.warn(f"{f['provider']} {f['stage']} failed: {f['error']}")
            if f.get("remedy"):
                log.info(f"  fix: {f['remedy']}")
    if args.probe_only:
        report(args, result, f"probe: results in {result['probe_results']}")
        return 0
    lines = [
        f"search: candidates={result['candidates_count']}, "
        f"existing references={result['known_count']}, "
        f"packets={len(result['screening_packets'])}",
        *(f"  {packet}" for packet in result["screening_packets"]),
    ]
    report(args, result, "\n".join(lines))
    if result["failures"] and not result["candidates_count"]:
        return EXIT_SOURCE
    return 0


def _handle_packets(args: argparse.Namespace) -> int:
    from academia.read.workflow_search import repacket

    packets = repacket(topic_dir(args.topic), args.size)
    text = "\n".join([f"packets={len(packets)}", *(f"  {packet}" for packet in packets)])
    report(args, {"packets": [str(p) for p in packets]}, text)
    return 0


def _handle_acquire(args: argparse.Namespace) -> int:
    td = topic_dir(args.topic)
    if args.dry_run:
        from academia.read.workflow_acquire import plan_acquire

        plans = plan_acquire(
            td,
            limit=args.limit,
            resolve_oa=not args.no_resolve_oa,
            http_only=args.http_only,
            rebuild_queue=args.rebuild_queue,
        )
        lines = []
        for plan in plans:
            lines.append(f"\n{plan['candidate_id']}: {plan['title'][:70]}")
            for source in plan["sources"] or [{"url": "(no source)", "transport": "-"}]:
                lines.append(f"  [{source['transport']:>7}] {source['url'][:110]}")
        lines.append(f"\n{len(plans)} paper(s) planned; nothing downloaded.")
        if args.http_only:
            lines.append("(http-only mode: browser transports skipped)")
        report(args, {"plans": plans}, "\n".join(lines))
        return 0

    from academia.read.workflow_acquire import run_acquire

    result = run_acquire(
        td,
        profile=args.profile,
        browser_channel=args.browser_channel,
        queue_only=args.queue_only,
        candidate_ids=args.candidate_id,
        approved_by=args.approved_by,
        limit=args.limit,
        resolve_oa=not args.no_resolve_oa,
        http_only=args.http_only,
        rebuild_queue=args.rebuild_queue,
    )
    report(
        args,
        result,
        f"acquire: downloaded={result.get('downloaded', 0)}, "
        f"manifest={result.get('manifest_path', 'none')}",
    )
    return 0


def _handle_ingest(args: argparse.Namespace) -> int:
    from academia.read.workflow_ingest import run_ingest

    result = run_ingest(topic_dir(args.topic), paper_ids=args.paper_ids, dry_run=args.dry_run)
    if args.dry_run:
        text = (
            f"ingest (dry-run): pending={result.get('pending', 0)}, "
            f"cached={result.get('skipped', 0)}"
        )
    else:
        text = (
            f"ingest: ok={result.get('succeeded', 0)}, fail={result.get('failed', 0)}, "
            f"skip={result.get('skipped', 0)}"
        )
    report(args, result, text)
    return 0


def _handle_import_screening(args: argparse.Namespace) -> int:
    td = topic_dir(args.topic)
    candidates_path = td / "search" / "candidates_ranked.jsonl"
    if not candidates_path.exists():
        raise UsageError(
            f"{candidates_path} not found",
            remedy=f"run `academia read search --topic {args.topic}` first",
        )
    n = import_agent_screening(candidates_path, [Path(p) for p in args.batch], td / "screening")
    report(args, {"merged": n}, f"import-screening: merged={n}")
    return 0


def _handle_read(args: argparse.Namespace) -> int:
    from academia.read.workflow_read import run_read

    card = run_read(topic_dir(args.topic), args.paper, lens=args.lens, model=args.model)
    report(
        args,
        card,
        f"read: verdict={card.get('verdict', '?')}, confidence={card.get('confidence', 0):.0%}",
    )
    return 0


def _handle_synthesize(args: argparse.Namespace) -> int:
    from academia.read.workflow_read import run_synthesize

    synthesis = run_synthesize(topic_dir(args.topic), paper_ids=args.paper_ids, model=args.model)
    report(
        args,
        {"synthesis": synthesis},
        synthesis[:500] + ("..." if len(synthesis) > 500 else ""),
    )
    return 0


def _handle_export(args: argparse.Namespace) -> int:
    from academia.read.workflow_export import run_export

    out = run_export(topic_dir(args.topic), format=args.format, paper_ids=args.paper_ids)
    report(args, {"exported": str(out)}, f"exported: {out}")
    return 0


def _handle_stats(args: argparse.Namespace) -> int:
    """Statistics are a JSON document either way."""
    from academia.read.workflow_export import run_stats

    log.emit(run_stats(topic_dir(args.topic), plots=args.plots))
    return 0


def _handle_zotero_sync(args: argparse.Namespace) -> int:
    from academia.read.zotero.zotero import screening_to_sync, sync_papers

    td = topic_dir(args.topic)
    to_sync = screening_to_sync(td)
    if not to_sync:
        report(
            args,
            {"synced": 0, "skipped": 0, "errors": 0},
            "No papers with decision 'include' or 'maybe' to sync.",
        )
        return 0

    log.info(f"Syncing {len(to_sync)} papers to Zotero...")
    results = sync_papers(
        to_sync,
        workspace_dir=td,
        collection=args.collection,
        skip_existing=not args.force,
    )
    ok = sum(1 for r in results if r.item_key and not r.error)
    skipped = sum(1 for r in results if "already synced" in r.error)
    errors = sum(1 for r in results if r.error and "already synced" not in r.error)
    report(
        args,
        {"synced": ok, "skipped": skipped, "errors": errors},
        f"Done: {ok} synced, {skipped} skipped, {errors} errors",
    )
    return 0 if errors == 0 else 1


def _handle_zotero_status(args: argparse.Namespace) -> int:
    from academia.read.zotero.zotero import registry_summary

    td = topic_dir(args.topic)
    summary = registry_summary(td)
    lines = [
        f"Workspace: {td.name}",
        f"Registry:  {summary['registry_path']}",
        f"Synced:    {summary['total_synced']} papers",
        f"  with PDF:  {summary['pdf_attached']}",
        f"  with notes:{summary['notes_synced']}",
    ]
    if summary["entries"]:
        lines.append(f"\n{'ID':<24s} {'Zotero Key':<10s} {'Title':<60s} {'PDF':<5s}")
        lines.append("-" * 103)
        for e in summary["entries"]:
            title = (e.get("title", "") or "")[:58]
            pdf = "✓" if e.get("pdf_attached") else "—"
            lines.append(
                f"{e['candidate_id']:<24s} {e.get('zotero_key', ''):<10s} {title:<60s} {pdf:<5s}"
            )
    report(args, summary, "\n".join(lines))
    return 0


def _handle_zotero_import(args: argparse.Namespace) -> int:
    from academia.read.zotero import zotero_maintenance as zm
    from academia.read.zotero.zotero_import import import_workspace_pdfs

    api_key, library_id, library_type = _zotero_credentials(required=not args.dry_run)
    td = topic_dir(args.topic)
    zconf = zm.workspace_zotero(td)
    tags = zconf.get("tags") or [args.topic]
    collection_key = None
    if not args.dry_run:
        collection_key = zconf.get("collection_key") or None
        if not collection_key and zconf.get("collection_name"):
            collection_key = zm.find_collection_key(
                zconf["collection_name"], library_id, api_key, library_type
            )
            if not collection_key:
                raise _collection_not_found(zconf["collection_name"])

    results = import_workspace_pdfs(
        td,
        library_id,
        api_key,
        library_type,
        collection_key=collection_key,
        tags=tags,
        dry_run=args.dry_run,
        force=args.force,
        candidate_ids=args.candidate_id,
    )
    lines = []
    for r in results:
        line = f"  [{r.action}] {r.canonical}"
        if r.zotero_key:
            line += f" -> {r.zotero_key}"
        if r.duplicates:
            line += f" (+{r.duplicates} dup)"
        if r.action == "error":
            line += f"  ERROR: {r.detail}"
        lines.append(line)
    counts: dict[str, int] = {}
    for r in results:
        counts[r.action] = counts.get(r.action, 0) + 1
    lines.append(f"\nImport: {counts}")
    if not args.dry_run:
        lines.append(
            "Next: academia read zotero-maintain --topic <slug>, "
            "then zotero_update_search_database (MCP)"
        )
    payload = {"results": [vars(r) for r in results], "counts": counts}
    report(args, payload, "\n".join(lines))
    return 0 if counts.get("error", 0) == 0 else 1


def _handle_zotero_maintain(args: argparse.Namespace) -> int:
    from academia.read.zotero import zotero_maintenance as zm

    api_key, library_id, library_type = _zotero_credentials()
    td = topic_dir(args.topic)
    zconf = zm.workspace_zotero(td)
    collection_name = args.collection or zconf.get("collection_name") or args.topic
    # Prefer an explicit key: collection names are not unique in Zotero.
    collection_key = zconf.get("collection_key") or None
    if not collection_key:
        collection_key = zm.find_collection_key(collection_name, library_id, api_key, library_type)
    if not collection_key:
        raise _collection_not_found(collection_name)
    log.info(f"Collection: {collection_name} ({collection_key})")

    # Scope: registry items by default; --all widens to the whole collection.
    # An empty registry must mean "nothing to maintain" — never fall back to
    # an unscoped run against the shared collection.
    only_keys: set[str] | None = None
    if not args.whole_library:
        from academia.read.zotero.zotero import load_registry

        only_keys = {e["zotero_key"] for e in load_registry(td) if e.get("zotero_key")}
        log.info(f"Scope: {len(only_keys)} registry items (use --all for the whole collection)")
        if not only_keys:
            report(
                args,
                {"collection": collection_name, "enriched": [], "mirrored": {}},
                "Registry is empty — nothing to maintain. Run zotero-import first, or --all.",
            )
            return 0

    scope = "whole collection" if args.whole_library else "registry"
    log.info(f"Enriching bare items ({scope}){' [dry-run]' if args.dry_run else ''}...")
    results = zm.enrich_items(
        library_id, api_key, library_type, collection_key, dry_run=args.dry_run, only_keys=only_keys
    )
    lines = []
    for r in results:
        mark = "✓" if r.applied else ("·" if r.action == "no-match" else "✗")
        lines.append(
            f"  {mark} {r.key} [{r.action}] {r.title_before[:50]}"
            + (f" -> {r.detail[:60]}" if r.detail and r.applied else "")
        )
    applied = sum(1 for r in results if r.applied)
    lines.append(
        f"Enrich: {applied} updated, {sum(1 for r in results if r.action == 'no-match')} no-match, "
        f"{sum(1 for r in results if r.action == 'error')} errors"
    )

    log.info("Mirroring attachment files to local storage...")
    mirrors = zm.mirror_attachments(
        library_id, api_key, library_type, collection_key, dry_run=args.dry_run, only_keys=only_keys
    )
    for r in mirrors:
        if r.status in ("downloaded", "error"):
            lines.append(f"  {r.status}: {r.key}/{r.filename} {r.detail}")
    counts: dict[str, int] = {}
    for r in mirrors:
        counts[r.status] = counts.get(r.status, 0) + 1
    lines.append(f"Mirror: {counts}")
    payload = {
        "collection": collection_name,
        "enriched": [vars(r) for r in results],
        "mirrored": counts,
    }
    report(args, payload, "\n".join(lines))
    return 0


def _handle_login(args: argparse.Namespace) -> int:
    profile = Path(args.profile)
    if not profile.is_absolute():
        base = environment.text("LOCALAPPDATA") or str(Path.home())
        profile = Path(base) / "literature-review" / "browser-profiles" / args.profile
    from academia.documents.acquire.download import open_login

    code = open_login(
        profile,
        args.url,
        browser_channel=args.browser_channel,
        completion=args.completion,
        network_mode=args.network_mode,
    )
    if args.json:
        log.emit({"profile": str(profile), "exit": code})
    return code


def _handle_repair(args: argparse.Namespace) -> int:
    from academia.read.repair import repair_workspace

    result = repair_workspace(topic_dir(args.topic), dry_run=args.dry_run)
    text = "\n".join([*result.get("actions", []), result.get("status_table", "")])
    report(args, result, text)
    return 0


def _handle_probe(args: argparse.Namespace) -> int:
    code = run_probe(
        queries_path=Path(args.queries),
        out_dir=Path(args.out),
        provider=get_source(args.provider),
        query_id=args.query_id,
    )
    if args.json:
        log.emit({"out": args.out, "exit": code})
    return code


def _handle_dedupe_rank(args: argparse.Namespace) -> int:
    code = run_dedupe_rank([Path(p) for p in args.input], Path(args.out))
    if args.json:
        log.emit({"out": args.out, "exit": code})
    return code
