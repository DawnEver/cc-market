"""``academia read zotero-*`` handlers: credentials, sync, status, import, maintain."""

from __future__ import annotations

import argparse

from academia.cli.common import report
from academia.core import environment, log
from academia.core.errors import UsageError
from academia.read.workspace import topic_dir


def zotero_credentials(required: bool = True) -> tuple[str, str, str]:
    """(api_key, library_id, library_type) from the environment; UsageError when *required* and unset."""
    api_key = environment.text("ZOTERO_API_KEY")
    library_id = environment.text("ZOTERO_LIBRARY_ID")
    if required and (not api_key or not library_id):
        raise UsageError(
            "ZOTERO_API_KEY / ZOTERO_LIBRARY_ID not set",
            remedy="set both in the research tree's .env (zotero.org/settings/keys)",
        )
    return api_key, library_id, environment.text("ZOTERO_LIBRARY_TYPE", "user")


def collection_not_found(name: str) -> UsageError:
    return UsageError(
        f"Zotero collection not found: {name!r}",
        remedy="create it in Zotero, or name another with --collection (or [zotero] in workspace.toml)",
    )


def handle_zotero_sync(args: argparse.Namespace) -> int:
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


def handle_zotero_status(args: argparse.Namespace) -> int:
    from academia.read.zotero.zotero_registry import registry_summary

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


def handle_zotero_import(args: argparse.Namespace) -> int:
    from academia.read.zotero import zotero_maintenance as zm
    from academia.read.zotero.zotero_import import import_workspace_pdfs

    api_key, library_id, library_type = zotero_credentials(required=not args.dry_run)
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
                raise collection_not_found(zconf["collection_name"])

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


def handle_zotero_maintain(args: argparse.Namespace) -> int:
    from academia.read.zotero import zotero_maintenance as zm

    api_key, library_id, library_type = zotero_credentials()
    td = topic_dir(args.topic)
    zconf = zm.workspace_zotero(td)
    collection_name = args.collection or zconf.get("collection_name") or args.topic
    # Prefer an explicit key: collection names are not unique in Zotero.
    collection_key = zconf.get("collection_key") or None
    if not collection_key:
        collection_key = zm.find_collection_key(collection_name, library_id, api_key, library_type)
    if not collection_key:
        raise collection_not_found(collection_name)
    log.info(f"Collection: {collection_name} ({collection_key})")

    # Scope: registry items by default; --all widens to the whole collection.
    # An empty registry must mean "nothing to maintain" — never fall back to
    # an unscoped run against the shared collection.
    only_keys: set[str] | None = None
    if not args.whole_library:
        from academia.read.zotero.zotero_registry import load_registry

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
