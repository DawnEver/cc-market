"""``academia read`` pipeline handlers: init, search, acquire, ingest, screen, read, export."""

from __future__ import annotations

import argparse
from pathlib import Path

from academia.cli.common import report
from academia.core import environment, log
from academia.core.errors import EXIT_SOURCE, UsageError
from academia.read.dedupe import run_dedupe_rank
from academia.read.screen import import_agent_screening
from academia.read.search import run_probe
from academia.read.workspace import create_workspace, topic_dir
from academia.sources import get_source


def handle_init(args: argparse.Namespace) -> int:
    """Create workspace directory and workspace.toml."""
    ws_dir, created = create_workspace(args.topic, language=args.language)
    state = "Created workspace" if created else "Workspace already exists"
    report(
        args,
        {"topic": args.topic, "workspace": str(ws_dir), "created": created},
        f"{state} for {args.topic!r}: {ws_dir}",
    )
    return 0


def handle_search(args: argparse.Namespace) -> int:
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


def handle_packets(args: argparse.Namespace) -> int:
    from academia.read.workflow_search import repacket

    packets = repacket(topic_dir(args.topic), args.size)
    text = "\n".join([f"packets={len(packets)}", *(f"  {packet}" for packet in packets)])
    report(args, {"packets": [str(p) for p in packets]}, text)
    return 0


def handle_acquire(args: argparse.Namespace) -> int:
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


def handle_ingest(args: argparse.Namespace) -> int:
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


def handle_import_screening(args: argparse.Namespace) -> int:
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


def handle_read(args: argparse.Namespace) -> int:
    from academia.read.workflow_read import run_read

    card = run_read(topic_dir(args.topic), args.paper, lens=args.lens, model=args.model)
    report(
        args,
        card,
        f"read: verdict={card.get('verdict', '?')}, confidence={card.get('confidence', 0):.0%}",
    )
    return 0


def handle_synthesize(args: argparse.Namespace) -> int:
    from academia.read.workflow_read import run_synthesize

    synthesis = run_synthesize(topic_dir(args.topic), paper_ids=args.paper_ids, model=args.model)
    report(
        args,
        {"synthesis": synthesis},
        synthesis[:500] + ("..." if len(synthesis) > 500 else ""),
    )
    return 0


def handle_export(args: argparse.Namespace) -> int:
    from academia.read.workflow_export import run_export

    out = run_export(topic_dir(args.topic), format=args.format, paper_ids=args.paper_ids)
    report(args, {"exported": str(out)}, f"exported: {out}")
    return 0


def handle_stats(args: argparse.Namespace) -> int:
    """Statistics are a JSON document either way."""
    from academia.read.workflow_export import run_stats

    log.emit(run_stats(topic_dir(args.topic), plots=args.plots))
    return 0


def handle_login(args: argparse.Namespace) -> int:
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


def handle_repair(args: argparse.Namespace) -> int:
    from academia.read.repair import repair_workspace

    result = repair_workspace(topic_dir(args.topic), dry_run=args.dry_run)
    text = "\n".join([*result.get("actions", []), result.get("status_table", "")])
    report(args, result, text)
    return 0


def handle_probe(args: argparse.Namespace) -> int:
    code = run_probe(
        queries_path=Path(args.queries),
        out_dir=Path(args.out),
        provider=get_source(args.provider),
        query_id=args.query_id,
    )
    if args.json:
        log.emit({"out": args.out, "exit": code})
    return code


def handle_dedupe_rank(args: argparse.Namespace) -> int:
    code = run_dedupe_rank([Path(p) for p in args.input], Path(args.out))
    if args.json:
        log.emit({"out": args.out, "exit": code})
    return code
