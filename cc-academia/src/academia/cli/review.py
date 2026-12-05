"""``academia review`` — the deterministic half of manuscript review.

Only ingest and status live here. Everything else the workflow does is a model
reading the paper and arguing with itself about it, which belongs in the skill
rather than in a command. The reason this exists at all is that
``skills/review/01-ingest.md`` needs a command that will still be
there after the migration; it used to call ``python -m scripts.ingest`` from a
repository layout that no longer exists.
"""

from __future__ import annotations

import argparse

from academia.cli.common import add_command, add_task
from academia.core import log, paths
from academia.core.errors import EXIT_OK, UsageError
from academia.review import ingest as ms_ingest


def run_ingest(args: argparse.Namespace) -> int:
    workspace = ms_ingest.run(args.pdf, slug=args.slug)
    sections = sorted((workspace.text_dir / "md").glob("*.md"))
    payload = {
        "slug": workspace.slug,
        "workspace": str(workspace.root),
        "entry": str(workspace.entry),
        "sections": [p.name for p in sections],
        "next": "read 1-paper-text/paper.md, then 02-literature.md",
    }
    if args.json:
        log.emit(payload)
    else:
        log.info(f"workspace: {workspace.root}")
        log.info(f"  entry   : {workspace.entry}")
        log.info(f"  sections: {len(sections)}")
        log.info(f"  next    : {payload['next']}")
    return EXIT_OK


def run_status(args: argparse.Namespace) -> int:
    root = paths.ongoing_root(ms_ingest.WORKFLOW)
    if args.slug:
        workspace = root / args.slug
        if not workspace.exists():
            raise UsageError(
                f"workspace not found: {workspace}",
                remedy="list the workspaces with `academia review status`, or ingest the PDF with "
                "`academia review ingest <pdf>`",
            )
        stages = {
            "pdf": (workspace / ms_ingest.RAW_PDF).exists(),
            "ingested": (workspace / ms_ingest.TEXT_DIR / "paper.md").exists(),
        }
        payload = {"slug": args.slug, "workspace": str(workspace), "stages": stages}
    else:
        slugs = sorted(p.name for p in root.iterdir() if p.is_dir()) if root.exists() else []
        payload = {"root": str(root), "workspaces": slugs}

    if args.json:
        log.emit(payload)
    else:
        for key, value in payload.items():
            log.info(f"{key}: {value}")
    return EXIT_OK


def register(sub) -> None:
    commands = add_task(
        sub, "review", help="Manuscript review: decompose a submission into reviewable sections."
    )
    ingest = add_command(
        commands, "ingest", run_ingest, help="PDF -> per-section markdown and figures."
    )
    ingest.add_argument("pdf", help="Manuscript PDF.")
    ingest.add_argument("--slug", help="Workspace name; derived from the filename otherwise.")

    status = add_command(
        commands, "status", run_status, help="Show one workspace, or list them all."
    )
    status.add_argument("--slug")
