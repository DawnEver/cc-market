"""Zotero sync — priority chain: zotero-mcp → SQLite → Better BibTeX CAYW.

Principles:
  - One workspace → one flat Zotero collection (no nested subcollections).
  - Zotero is for human reading & PDF storage, not complex taxonomy.
  - The workspace's zotero_registry.jsonl is the bridge — it tracks every
    paper's candidate_id ↔ zotero_key mapping.
  - Agent uses MCP tools directly for interactive operations
  this module
    handles batch sync from the CLI.

Backends (priority order):
  1. zotero-mcp (54yyyu/zotero-mcp) — full read/write while Zotero runs.
  2. SQLite — direct DB writes with PDF
  Zotero must be CLOSED.
  3. Better BibTeX CAYW — citation-only import
  no PDF attachment.
"""

from __future__ import annotations

import hashlib
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from academia.core.errors import UsageError
from academia.core.jsonl import read_jsonl
from academia.core.text import normalize_doi
from academia.read.zotero.cayw import (
    cayw_available,
    cayw_import,
    paper_to_bibtex,
)
from academia.read.zotero.mcp_client import ZoteroMCPClient, ZoteroMCPError
from academia.read.zotero.registry import (
    find_in_registry,
    load_registry,
    registry_path,
    save_registry,
    upsert_registry,
)
from academia.read.zotero.sqlite import (
    ZOTERO_DB,
    sqlite_add_paper,
    sqlite_add_to_collection,
    sqlite_available,
    sqlite_find_or_create_collection,
)

# ── Per-paper result ─────────────────────────────────────────────────


@dataclass
class SyncResult:
    paper_index: int
    title: str
    backend: str  # "zotero_mcp" | "sqlite" | "cayw"
    item_key: str = ""
    attachment: bool = False
    error: str = ""


# ── Dedup helpers ─────────────────────────────────────────────────────


def _dedup_key(paper: dict[str, Any]) -> str | None:
    doi = normalize_doi(paper.get("doi"))
    if doi:
        return f"doi:{doi}"
    arxiv = str((paper.get("provider_raw") or {}).get("arxiv_id", "")).strip()
    if arxiv:
        return f"arxiv:{arxiv}"
    title = str(paper.get("title", "")).strip().lower()
    year = paper.get("year", "")
    if title:
        return f"title:{title[:80]}|{year}"
    return None


def _validate_pdf(pdf_path: str | None, expected_sha256: str | None = None) -> bool:
    if not pdf_path:
        return False
    p = Path(pdf_path)
    if not p.is_file() or p.stat().st_size < 100:
        return False
    with p.open("rb") as f:
        if f.read(4) != b"%PDF":
            return False
    return not (expected_sha256 and hashlib.sha256(p.read_bytes()).hexdigest() != expected_sha256)


# ── Main sync ─────────────────────────────────────────────────────────


def _derive_collection_name(workspace_dir: Path) -> str:
    """Derive the Zotero collection name from the workspace directory name.

    The workspace slug IS the collection name — simple, flat, predictable.
    """
    return workspace_dir.name


def _paper_to_registry_entry(
    paper: dict[str, Any],
    zotero_key: str,
    collection_name: str,
    has_pdf: bool = False,
) -> dict[str, Any]:
    """Build a registry entry from a paper dict + sync result."""

    return {
        "candidate_id": str(paper.get("candidate_id", "")),
        "zotero_key": zotero_key,
        "title": str(paper.get("title", ""))[:200],
        "doi": str(paper.get("doi", "")),
        "date_synced": datetime.now(UTC).isoformat(),
        "pdf_attached": has_pdf,
        "notes_synced": False,
        "zotero_collection": collection_name,
    }


def sync_papers(
    papers: list[dict[str, Any]],
    workspace_dir: Path | None = None,
    collection: str | None = None,
    db_path: Path | None = None,
    skip_existing: bool = True,
) -> list[SyncResult]:
    """Sync papers into Zotero with the best available backend.

    Priority: zotero-mcp → SQLite → CAYW.

    If *workspace_dir* is given, the collection name is derived from the
    workspace slug and the zotero_registry.jsonl is maintained.

    Each paper dict may contain:
        candidate_id, title, authors, abstract, year, venue, doi, url,
        pdf_path, pdf_sha256, provider_raw.arxiv_id
    """
    results: list[SyncResult] = []
    seen: set[str] = set()

    # Resolve collection name
    if collection:
        coll_name = collection
    elif workspace_dir:
        coll_name = _derive_collection_name(workspace_dir)
    else:
        coll_name = "Literature Review"

    # Load existing registry for dedup
    registry: list[dict[str, Any]] = []
    if workspace_dir:
        registry = load_registry(workspace_dir)
        if skip_existing:
            existing_keys = {e["candidate_id"] for e in registry if e.get("zotero_key")}
            print(f"Registry: {len(existing_keys)} papers already synced, will skip duplicates.\n")
        else:
            existing_keys: set[str] = set()
    else:
        existing_keys = set()

    # ── 1. zotero-mcp ──────────────────────────────────────────
    mcp = ZoteroMCPClient()
    if mcp.available():
        print(f"Backend: zotero-mcp (Zotero running, full write + PDF)\nCollection: {coll_name}\n")
        try:
            mcp.ensure_collection(coll_name)
            for i, p in enumerate(papers):
                title = str(p.get("title", ""))[:80]
                cid = str(p.get("candidate_id", ""))

                # Skip if already in registry
                if cid and cid in existing_keys:
                    existing = find_in_registry(registry, cid)
                    zk = (existing or {}).get("zotero_key", "")
                    results.append(
                        SyncResult(
                            i,
                            title,
                            "zotero_mcp",
                            item_key=zk,
                            error="already synced (registry)",
                        )
                    )
                    continue

                # Dedup within this batch
                dk = _dedup_key(p)
                if dk and dk in seen:
                    results.append(
                        SyncResult(
                            i,
                            title,
                            "zotero_mcp",
                            error="duplicate (skipped)",
                        )
                    )
                    continue
                if dk:
                    seen.add(dk)

                doi = p.get("doi", "")
                pdf_path = p.get("pdf_path", "")
                pdf_ok = _validate_pdf(pdf_path, p.get("pdf_sha256"))

                try:
                    key: str | None = None
                    has_attachment = False

                    # Strategy: prefer DOI-based add (auto metadata + OA PDF cascade)
                    if doi:
                        key = mcp.add_by_doi(doi, pdf_path if pdf_ok else None, coll_name)
                        has_attachment = True

                    # Fall back to PDF import if no DOI or DOI failed
                    if not key and pdf_ok:
                        key = mcp.import_pdf(Path(pdf_path), coll_name)
                        has_attachment = True

                    # Last resort: BibTeX
                    if not key:
                        bibtex = paper_to_bibtex(p, f"LR-{p.get('year', '?')}-{i + 1:02d}")
                        key = mcp.add_by_bibtex(bibtex, coll_name)
                        has_attachment = False

                    # Ensure in collection
                    if key and coll_name:
                        mcp.add_to_collection(key, coll_name)

                    if key:
                        print(f"  ✓ {title}")
                        results.append(
                            SyncResult(
                                i,
                                title,
                                "zotero_mcp",
                                item_key=key,
                                attachment=has_attachment,
                            )
                        )
                        # Update registry
                        if workspace_dir and cid:
                            entry = _paper_to_registry_entry(p, key, coll_name, has_attachment)
                            upsert_registry(registry, entry)
                    else:
                        results.append(
                            SyncResult(
                                i,
                                title,
                                "zotero_mcp",
                                error="all add methods returned no key",
                            )
                        )
                except ZoteroMCPError as e:
                    print(f"  ✗ {title} — {e}")
                    results.append(SyncResult(i, title, "zotero_mcp", error=str(e)))
        finally:
            mcp.close()
            # Persist registry after sync
            if workspace_dir:
                save_registry(workspace_dir, registry)
                print(
                    f"\nRegistry updated: {registry_path(workspace_dir)} ({len(registry)} entries)"
                )
        return results

    # ── 2. SQLite (Zotero closed) ───────────────────────────────
    if sqlite_available():
        print(f"Backend: SQLite (Zotero closed, full write + PDF)\nCollection: {coll_name}\n")
        db = db_path or ZOTERO_DB
        conn = sqlite3.connect(str(db))
        try:
            coll_id = sqlite_find_or_create_collection(conn, coll_name)
            for i, p in enumerate(papers):
                title = str(p.get("title", ""))[:80]
                cid = str(p.get("candidate_id", ""))

                if cid and cid in existing_keys:
                    existing = find_in_registry(registry, cid)
                    zk = (existing or {}).get("zotero_key", "")
                    results.append(
                        SyncResult(
                            i,
                            title,
                            "sqlite",
                            item_key=zk,
                            error="already synced (registry)",
                        )
                    )
                    continue

                dk = _dedup_key(p)
                if dk and dk in seen:
                    results.append(
                        SyncResult(
                            i,
                            title,
                            "sqlite",
                            error="duplicate (skipped)",
                        )
                    )
                    continue
                if dk:
                    seen.add(dk)
                pdf_path = p.get("pdf_path", "")
                pdf_ok = _validate_pdf(pdf_path, p.get("pdf_sha256"))
                try:
                    item_id, zkey = sqlite_add_paper(
                        conn,
                        title=p.get("title", ""),
                        authors=p.get("authors", []),
                        abstract=p.get("abstract", ""),
                        year=p.get("year"),
                        venue=p.get("venue", ""),
                        doi=p.get("doi", ""),
                        url=p.get("url", ""),
                        pdf_path=pdf_path if pdf_ok else None,
                    )
                    sqlite_add_to_collection(conn, item_id, coll_id)
                    print(f"  ✓ {title}")
                    results.append(
                        SyncResult(
                            i,
                            title,
                            "sqlite",
                            item_key=zkey,
                            attachment=pdf_ok,
                        )
                    )
                    if workspace_dir and cid:
                        entry = _paper_to_registry_entry(p, zkey, coll_name, pdf_ok)
                        upsert_registry(registry, entry)
                except Exception as e:
                    print(f"  ✗ {title} — {e}")
                    results.append(SyncResult(i, title, "sqlite", error=str(e)))
        finally:
            conn.commit()
            conn.close()
            if workspace_dir:
                save_registry(workspace_dir, registry)
                print(
                    f"\nRegistry updated: {registry_path(workspace_dir)} ({len(registry)} entries)"
                )
        return results

    # ── 3. CAYW (citation only) ─────────────────────────────────
    if cayw_available():
        print(f"Backend: CAYW (Zotero running, citation only, no PDF)\nCollection: {coll_name}\n")
        for i, p in enumerate(papers):
            title = str(p.get("title", ""))[:80]
            cid = str(p.get("candidate_id", ""))

            if cid and cid in existing_keys:
                existing = find_in_registry(registry, cid)
                zk = (existing or {}).get("zotero_key", "")
                results.append(
                    SyncResult(
                        i,
                        title,
                        "cayw",
                        item_key=zk,
                        error="already synced (registry)",
                    )
                )
                continue

            dk = _dedup_key(p)
            if dk and dk in seen:
                results.append(
                    SyncResult(
                        i,
                        title,
                        "cayw",
                        error="duplicate (skipped)",
                    )
                )
                continue
            if dk:
                seen.add(dk)
            cite_key = f"LR-{p.get('year', '?')}-{i + 1:02d}"
            if cayw_import(paper_to_bibtex(p, cite_key)):
                print(f"  ✓ {title}")
                results.append(SyncResult(i, title, "cayw"))
            else:
                print(f"  ✗ {title}")
                results.append(SyncResult(i, title, "cayw", error="import failed"))
        print(
            f"\nItems in Zotero inbox. Drag to '{coll_name}' collection.\n"
            f"Note: CAYW does not support registry tracking (no Zotero key returned)."
        )
        return results

    raise UsageError(
        "no Zotero backend available",
        remedy="set ZOTERO_API_KEY and ZOTERO_LIBRARY_ID (web API); or close Zotero for SQLite sync; "
        "or install Better BibTeX for CAYW import",
    )


def screening_to_sync(workspace_dir: Path) -> list[dict[str, Any]]:
    """Screening decisions to sync (include or maybe), from stage 1, else stage 2; UsageError when the
    workspace has neither. Unparseable lines are skipped."""
    screening_dir = workspace_dir / "screening"
    path = next(
        (
            p
            for p in (
                screening_dir / "screening_stage1.jsonl",
                screening_dir / "screening_stage2.jsonl",
            )
            if p.exists()
        ),
        None,
    )
    if path is None:
        raise UsageError(
            f"no screening file under {screening_dir}",
            remedy=f"run `academia read search --topic {workspace_dir.name}`, then "
            "`academia read import-screening`",
        )
    rows = read_jsonl(path, tolerant=True)
    return [r for r in rows if r.get("decision") in ("include", "maybe")]
