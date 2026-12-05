"""Workspace repair: migrate files written by earlier versions, then rebuild pipeline state.

The single entry point for recovering from drift. Migration rewrites a file
once (fields retired from the schema, the old screening-file layout); the
state pass only adds missing ledger entries and regenerates derived files
(queue CSV, manifest) from the authoritative sources (screening JSONL, ledger
JSONL, PDFs on disk). It never deletes papers or decisions.
"""

from __future__ import annotations

import contextlib
import json
import shutil
from pathlib import Path
from typing import Any

from academia.core.errors import UsageError
from academia.core.models import utcnow
from academia.documents.acquire.types import Attempt, DownloadRecord, Outcome
from academia.documents.acquire.verify import safe_filename, sha256_file, validate_pdf
from academia.read.ingest_pipeline import ingest_slug

# ---------------------------------------------------------------------------
# Layout migration: the pre-unification directory name
# ---------------------------------------------------------------------------

#: The directory literature review used before it adopted ongoing/ and archive/.
_OLD_ONGOING = "workspaces"


def migrate_layout(review_root: Path, dry_run: bool = False) -> list[str]:
    """Rename ``<review_root>/workspaces`` to ``ongoing`` once. Returns one line per action."""
    old, new = review_root / _OLD_ONGOING, review_root / "ongoing"
    if not old.is_dir():
        return []
    if new.exists():
        raise UsageError(
            f"both {old} and {new} exist",
            remedy=f"move the topics you keep from {old} into {new}, delete {old}, then rerun "
            "`academia read repair`",
        )
    action = f"{review_root.name}: renamed {_OLD_ONGOING}/ to ongoing/"
    if dry_run:
        return [f"[dry-run] {action}"]
    old.rename(new)
    return [action]


# ---------------------------------------------------------------------------
# Ledger repair: scan PDFs on disk
# ---------------------------------------------------------------------------


def _find_queue_item_for_pdf(
    pdf_stem: str, queue_items: list[dict[str, Any]]
) -> dict[str, Any] | None:
    """Match a PDF filename stem to a queue item by candidate_id or title."""
    # Try exact candidate_id match in stem
    for item in queue_items:
        cid = str(item.get("candidate_id") or "")
        cid_slug = safe_filename(cid, 40)
        if cid_slug.lower() in pdf_stem.lower():
            return item
    # Try title substring match
    for item in queue_items:
        title = str(item.get("title") or "")
        title_slug = safe_filename(title, 40)
        if title_slug.lower() in pdf_stem.lower():
            return item
    return None


def repair_ledger(
    pdf_dir: Path,
    ledger_path: Path,
    queue_items: list[dict[str, Any]],
) -> dict[str, int]:
    """Scan *pdf_dir* for PDFs and add missing entries to the ledger.

    Returns counts: {added, already_known, invalid}.
    """
    from academia.documents.acquire import ledger as ledger_mod

    pdf_dir = Path(pdf_dir)
    existing = ledger_mod.verified_downloads(ledger_path)
    added = 0
    invalid = 0

    for pdf_path in sorted(pdf_dir.glob("*.pdf")):
        try:
            validate_pdf(pdf_path)
        except (OSError, ValueError):
            invalid += 1
            continue

        file_sha = sha256_file(pdf_path)

        # Check if already in ledger (by SHA or path)
        already_known = False
        for _cid, record in existing.items():
            if record.sha256 == file_sha:
                already_known = True
                break
            if record.pdf_path and Path(record.pdf_path).resolve() == pdf_path.resolve():
                already_known = True
                break
        if already_known:
            continue

        # Try to match to a queue item
        matched = _find_queue_item_for_pdf(pdf_path.stem, queue_items)
        cid = str(matched.get("candidate_id") or "") if matched else pdf_path.stem[:40]
        title = str(matched.get("title") or "") if matched else pdf_path.stem[:80]

        record = DownloadRecord(
            candidate_id=cid,
            title=title,
            outcome=Outcome.DOWNLOADED,
            timestamp=utcnow(),
            pdf_path=str(pdf_path.resolve()),
            sha256=file_sha,
            source_url="recovered by repair",
            attempts=[Attempt("recovered by repair", "manual", Outcome.DOWNLOADED)],
        )
        ledger_mod.append(ledger_path, record)
        added += 1

    ledger_mod.write_csv_mirror(ledger_path)
    return {"added": added, "already_known": len(existing), "invalid": invalid}


# ---------------------------------------------------------------------------
# File migration: retired schema fields, old layouts
# ---------------------------------------------------------------------------


def _drop(table: dict[str, Any], dotted: str) -> Any:
    *parents, leaf = dotted.split(".")
    for key in parents:
        table = table.get(key, {})
    return table.pop(leaf, None) if isinstance(table, dict) else None


def _migrate_queue(queue_path: Path, dry_run: bool) -> list[str]:
    """Drop the approval identity an earlier version stamped into the download queue;
    an item's ``approval.approved_at`` becomes its ``approved_at``."""
    import json

    from academia.read.acquire_pipeline import queue_retired_fields

    if not queue_path.is_file():
        return []
    artifact = json.loads(queue_path.read_text(encoding="utf-8"))
    retired = queue_retired_fields(artifact)
    if not retired:
        return []
    (artifact.get("screening_confirmation") or {}).pop("confirmed_by", None)
    for item in artifact.get("items", []):
        approval = item.pop("approval", None)
        if isinstance(approval, dict) and approval.get("approved_at"):
            item.setdefault("approved_at", approval["approved_at"])
    if not dry_run:
        queue_path.write_text(
            json.dumps(artifact, indent=2, ensure_ascii=True) + "\n", encoding="utf-8"
        )
    return [f"download_queue.json: removed retired field {f}" for f in retired]


def migrate_files(topic_dir: Path, dry_run: bool = False) -> list[str]:
    """Rewrite workspace.toml, research_brief.toml and queries.toml without their retired
    fields (models.RETIRED_FIELDS), strip the approval identity from the download queue,
    and hoist a screening_stage1.jsonl an old
    import-screening left inside a directory of that name. Returns one line per action.

    The year range and content types the retired tables held are not lost: they move
    into the brief's ``[constraints]``, the one place they live now. ``queries.toml
    [constraints]`` won over the brief before, so it wins here; ``workspace.toml
    [defaults]`` only fills what neither stated.
    """
    from academia.read.models import RETIRED_FIELDS
    from academia.read.schema import load_data
    from academia.read.workspace import toml_text

    actions: list[str] = []
    files = {name: topic_dir / name for name in RETIRED_FIELDS}
    data = {name: load_data(p) for name, p in files.items() if p.is_file()}
    dropped: dict[str, Any] = {}
    for name, table in data.items():
        for dotted in RETIRED_FIELDS[name]:
            value = _drop(table, dotted)
            if value is not None:
                dropped[dotted] = value
                actions.append(f"{name}: removed retired field {dotted}")
    brief = data.get("research_brief.toml")
    if brief is not None:
        constraints = brief.setdefault("constraints", {})
        for source, wins in (("constraints", True), ("defaults", False)):
            table = dropped.get(source)
            if not isinstance(table, dict):
                continue
            for key in ("year_from", "year_to", "content_types", "preferred_venues"):
                if (
                    key in table
                    and (wins or key not in constraints)
                    and constraints.get(key) != table[key]
                ):
                    constraints[key] = table[key]
                    actions.append(
                        f"research_brief.toml: constraints.{key} = {table[key]!r} (moved)"
                    )
    if not dry_run:
        for name, table in data.items():
            if any(line.startswith(name) for line in actions):
                files[name].write_text(toml_text(table), encoding="utf-8")

    actions += _migrate_queue(topic_dir / "download" / "download_queue.json", dry_run)

    stale = topic_dir / "screening" / "screening_stage1.jsonl"
    if stale.is_dir():
        nested = stale / "screening_stage1.jsonl"
        if not nested.is_file():
            raise UsageError(
                f"{stale} is a directory with no screening_stage1.jsonl inside",
                remedy=f"remove it, then rerun `academia read import-screening --topic {topic_dir.name}`",
            )
        actions.append("screening: hoisted screening_stage1.jsonl out of its stale directory")
        if not dry_run:
            # os.replace cannot move a file onto an existing directory on Windows.
            staged = stale.with_name("screening_stage1.jsonl.migrating")
            nested.replace(staged)
            shutil.rmtree(stale)
            staged.replace(stale)
    return [f"[dry-run] {a}" for a in actions] if dry_run else actions


# ---------------------------------------------------------------------------
# Full workspace repair
# ---------------------------------------------------------------------------


def repair_workspace(topic_dir: Path, dry_run: bool = False) -> dict[str, Any]:
    """One-shot repair of all pipeline state for a workspace.

    Scans actual files on disk, cross-references with screening data,
    and regenerates the ledger, queue CSV, and manifest. With *dry_run*
    only reports what would change without modifying anything.
    """
    topic_dir = topic_dir.expanduser().resolve()
    screening_path = topic_dir / "screening" / "screening_stage1.jsonl"
    pdf_dir = topic_dir / "download" / "pdfs"
    ingest_root = topic_dir / "ingest"
    ledger_path = topic_dir / "download" / "ledger.jsonl"
    queue_json = topic_dir / "download" / "download_queue.json"
    topic_dir / "handoff" / "download_manifest.json"

    result: dict[str, Any] = {
        "workspace": str(topic_dir),
        "screening_exists": screening_path.exists(),
        "pdfs_found": 0,
        "ledger_entries": 0,
        "ingest_dirs_found": 0,
        "queue_items": 0,
        "manifest_papers": 0,
        "actions": migrate_files(topic_dir, dry_run),
    }

    # --- Load screening ---
    screening_rows: list[dict[str, Any]] = []
    if screening_path.exists():
        for line in screening_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            with contextlib.suppress(json.JSONDecodeError):
                screening_rows.append(json.loads(line))
    result["screening_rows"] = len(screening_rows)

    # --- Load queue items for matching ---
    queue_items: list[dict[str, Any]] = []
    if queue_json.exists():
        artifact = json.loads(queue_json.read_text(encoding="utf-8"))
        queue_items = list(artifact.get("items", []))
        result["queue_items"] = len(queue_items)

    # --- Repair ledger from PDFs on disk ---
    if pdf_dir.exists():
        result["pdfs_found"] = len(list(pdf_dir.glob("*.pdf")))
        if not dry_run:
            ledger_counts = repair_ledger(pdf_dir, ledger_path, queue_items + screening_rows)
        else:
            # Count what would be added without writing
            from academia.documents.acquire import ledger as ledger_mod2

            existing = ledger_mod2.verified_downloads(ledger_path)
            ledger_counts = {"added": 0, "already_known": len(existing), "invalid": 0}
            for pdf_path in sorted(pdf_dir.glob("*.pdf")):
                try:
                    validate_pdf(pdf_path)
                except (OSError, ValueError):
                    ledger_counts["invalid"] += 1
                    continue
                file_sha = sha256_file(pdf_path)
                if not any(r.sha256 == file_sha for r in existing.values()):
                    ledger_counts["added"] += 1
        result["ledger_repair"] = ledger_counts
        prefix = "[dry-run] would add" if dry_run else ""
        result["actions"].append(
            f"Ledger: {prefix} {ledger_counts['added']} added, "
            f"{ledger_counts['already_known']} already known, "
            f"{ledger_counts['invalid']} invalid"
        )

    from academia.documents.acquire import ledger as ledger_mod

    verified = ledger_mod.verified_downloads(ledger_path)
    result["ledger_entries"] = len(verified)

    # --- Move old title-based ingest dirs to their canonical CID name ---
    renamed: dict[str, str] = {}
    if ingest_root.exists():
        ingest_dirs = [
            d
            for d in ingest_root.iterdir()
            if d.is_dir() and (d / "1-paper-text" / "paper.md").exists()
        ]
        result["ingest_dirs_found"] = len(ingest_dirs)
        cids = [str(r.get("candidate_id") or "") for r in screening_rows + queue_items]
        canonical_names = {ingest_slug(c) for c in cids if c}
        for d in sorted(ingest_dirs):
            if d.name in canonical_names:
                continue
            try:
                content = (d / "1-paper-text" / "paper.md").read_text(encoding="utf-8")[:16384]
            except (OSError, UnicodeDecodeError):
                continue
            content = content.lower()
            for cid in cids:
                target = ingest_slug(cid) if cid else ""
                if (
                    target
                    and cid.lower() in content
                    and target not in renamed.values()
                    and not (ingest_root / target).exists()
                ):
                    renamed[d.name] = target
                    break
        if not dry_run:
            for old, new in renamed.items():
                (ingest_root / old).rename(ingest_root / new)
            ingest_dirs = [
                d
                for d in ingest_root.iterdir()
                if d.is_dir() and (d / "1-paper-text" / "paper.md").exists()
            ]
        if renamed:
            prefix = "[dry-run] would rename" if dry_run else "renamed"
            result["actions"].append(
                f"Ingest: {prefix} {len(renamed)} old-style directories to their candidate IDs"
            )

        result["ingest_dirs"] = [
            {"name": d.name, "has_card": (d / "paper_card.md").exists()}
            for d in sorted(ingest_dirs)
        ]
        result["actions"].append(
            f"Ingest: {len(ingest_dirs)} directories with paper.md, "
            f"{sum(1 for d in ingest_dirs if (d / 'paper_card.md').exists())} with paper cards"
        )

    # --- Rebuild manifest ---
    if queue_json.exists() and verified:
        from academia.read.acquire_pipeline import manifest_rows, write_download_manifest

        try:
            rows = manifest_rows(ledger_path, queue_json)
            result["manifest_papers"] = len(rows)
            if not dry_run and rows:
                write_download_manifest(rows, topic_dir / "handoff")
            prefix = "[dry-run] would write" if dry_run else "written"
            result["actions"].append(f"Manifest: {len(rows)} papers {prefix}")
        except Exception as exc:
            result["manifest_error"] = str(exc)
            result["actions"].append(f"Manifest error: {exc}")

    # --- Status table ---
    status_lines = ["", "=== CHP Pipeline Status ===", ""]
    status_lines.append(
        f"{'Candidate':<50s} {'PDF':<5s} {'Ingest':<7s} {'Card':<5s} {'Decision':<10s}"
    )
    status_lines.append("-" * 80)

    for row in screening_rows:
        cid = str(row.get("candidate_id", ""))
        if not cid:
            continue
        has_pdf = "Y" if cid in verified else "."
        ingest_dir = ingest_root / ingest_slug(cid)
        has_ingest = "Y" if ingest_dir.is_dir() else "."
        has_card = "Y" if (ingest_dir / "paper_card.md").exists() else "."
        decision = str(row.get("decision", "?"))[:10]
        status_lines.append(
            f"{cid[:48]:<50s} {has_pdf:<5s} {has_ingest:<7s} {has_card:<5s} {decision:<10s}"
        )

    # Also list queue-only items not in screening
    for item in queue_items:
        cid = str(item.get("candidate_id", ""))
        if not cid or any(str(r.get("candidate_id", "")) == cid for r in screening_rows):
            continue
        has_pdf = "Y" if cid in verified else "."
        ingest_dir = ingest_root / ingest_slug(cid)
        has_ingest = "Y" if ingest_dir.is_dir() else "."
        has_card = "Y" if (ingest_dir / "paper_card.md").exists() else "."
        decision = str(item.get("decision", "?"))[:10]
        status_lines.append(
            f"{cid[:48]:<50s} {has_pdf:<5s} {has_ingest:<7s} {has_card:<5s} {decision:<10s}"
        )

    result["renamed"] = renamed
    result["status_table"] = "\n".join(status_lines)

    return result
