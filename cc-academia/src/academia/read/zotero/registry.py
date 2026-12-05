"""The workspace zotero_registry.jsonl: candidate_id to Zotero key bridge."""

from __future__ import annotations

import contextlib
import json
from pathlib import Path
from typing import Any

# ── Registry (workspace ↔ Zotero bridge) ────────────────────────────────

REGISTRY_FILENAME = "zotero_registry.jsonl"


def registry_path(workspace_dir: Path) -> Path:
    """Path to the zotero_registry.jsonl for a workspace."""
    return workspace_dir / REGISTRY_FILENAME


def load_registry(workspace_dir: Path) -> list[dict[str, Any]]:
    """Load the Zotero registry for a workspace. Returns [] if missing."""
    rp = registry_path(workspace_dir)
    if not rp.exists():
        return []
    entries: list[dict[str, Any]] = []
    for line in rp.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            with contextlib.suppress(json.JSONDecodeError):
                entries.append(json.loads(line))
    return entries


def save_registry(workspace_dir: Path, entries: list[dict[str, Any]]) -> Path:
    """Atomically write the registry file."""
    rp = registry_path(workspace_dir)
    tmp = rp.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        for entry in entries:
            f.write(json.dumps(entry, ensure_ascii=True) + "\n")
    tmp.replace(rp)
    return rp


def find_in_registry(entries: list[dict[str, Any]], candidate_id: str) -> dict[str, Any] | None:
    """Find a registry entry by candidate_id. Returns None if not found."""
    for e in entries:
        if e.get("candidate_id") == candidate_id:
            return e
    return None


def upsert_registry(
    entries: list[dict[str, Any]], new_entry: dict[str, Any]
) -> list[dict[str, Any]]:
    """Add or replace a registry entry keyed by candidate_id. Returns mutated list."""
    cid = new_entry["candidate_id"]
    for i, e in enumerate(entries):
        if e.get("candidate_id") == cid:
            entries[i] = new_entry
            return entries
    entries.append(new_entry)
    return entries


def registry_summary(workspace_dir: Path) -> dict[str, Any]:
    """Quick summary of the registry state."""
    entries = load_registry(workspace_dir)
    total = len(entries)
    with_pdf = sum(1 for e in entries if e.get("pdf_attached"))
    with_notes = sum(1 for e in entries if e.get("notes_synced"))
    return {
        "registry_path": str(registry_path(workspace_dir)),
        "total_synced": total,
        "pdf_attached": with_pdf,
        "notes_synced": with_notes,
        "entries": entries,
    }
