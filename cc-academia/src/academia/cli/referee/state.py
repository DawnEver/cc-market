"""Referee bookkeeping commands: facts, status, contacts."""

from __future__ import annotations

import argparse
from pathlib import Path

from academia.cli.referee import common
from academia.core import environment, log, paths
from academia.core.errors import EXIT_OK, UsageError
from academia.referee import lookups as lookup_module
from academia.referee.workspace import open_workspace
from academia.store import db, facts
from academia.store import repository as repo


def run_facts(args: argparse.Namespace) -> int:
    """Merge every device's shared facts, then publish this device's."""
    directory = Path(args.dir).expanduser() if args.dir else paths.export_facts_dir()
    if directory is None:
        raise UsageError(
            "no facts folder",
            remedy="set ACADEMIA_FACTS_DIR, or run this from inside the data root with "
            "ACADEMIA_FACTS_SYNC=1, or pass --dir",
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
            log.info(f"next: academia referee {next_stage} --slug {state.slug}")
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

    with common.session(args) as conn:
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
            f"Look these up, then: academia referee enrich --slug {args.slug} --homepages <file.json>"
        )
    return EXIT_OK
