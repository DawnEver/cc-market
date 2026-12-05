"""Literature-review topic workspaces: create one, find one by slug."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path

from academia.core.errors import UsageError
from academia.core.paths import legacy_workspaces_root, ongoing_root

#: Stage directories every workspace starts with.
STAGES = ("search", "screening", "download", "handoff", "ingest", "reading", "notes", "export")


def slug_of(topic: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", topic.lower()).strip("-")


def _workspace_toml(slug: str, topic: str, language: str) -> str:
    return (
        f'workspace_id = "{slug}"\n'
        f'name = "{topic}"\n'
        f'description = ""\n'
        f'created_at = "{datetime.now(UTC).isoformat()}"\n'
        f"\n"
        f"lenses = []\n"
        f'providers = ["openalex"]\n'
        f'pdf_store = ""\n'
        f'parent = ""\n'
        f"\n"
        f"# Language of human-readable outputs (briefs, screening notes, cards, synthesis).\n"
        f'# BCP 47 tag, e.g. "zh-CN". Keys, enums, titles, authors and DOIs never change.\n'
        f"[output]\n"
        f'language = "{language}"\n'
        f"\n"
        f"# Zotero: one flat collection per workspace — no nested subcollections.\n"
        f"# The workspace slug IS the collection name.\n"
        f"# zotero_registry.jsonl tracks every paper's candidate_id ↔ zotero_key.\n"
        f"[zotero]\n"
        f'collection_key = ""\n'
        f'collection_name = "{slug}"\n'
        f'group_id = ""\n'
        f"sync_notes = true\n"
        f"sync_attachments = true\n"
        f"tags = []\n"
        f"\n"
        f"[defaults]\n"
        f"year_from = 2018\n"
        f"year_to = 2026\n"
        f'content_types = ["Journals", "Conferences"]\n'
        f"preferred_venues = []\n"
    )


def create_workspace(topic: str, *, language: str) -> tuple[Path, bool]:
    """Create the topic's workspace (stage directories and workspace.toml); ``(path, created)``, where
    ``created`` is False when it already existed (left untouched)."""
    slug = slug_of(topic)
    ws_dir = ongoing_root("literature-review") / slug
    if ws_dir.exists():
        return ws_dir, False
    ws_dir.mkdir(parents=True, exist_ok=True)
    for sub in STAGES:
        (ws_dir / sub).mkdir(exist_ok=True)
    (ws_dir / "workspace.toml").write_text(_workspace_toml(slug, topic, language), encoding="utf-8")
    return ws_dir, True


def topic_dir(slug: str) -> Path:
    """The workspace directory of a topic slug; UsageError naming the fix when it is missing or still
    under the old layout."""
    d = ongoing_root("literature-review") / slug
    if d.exists():
        return d
    legacy = legacy_workspaces_root("literature-review")
    if legacy is not None and (legacy / slug).exists():
        raise UsageError(
            f"this topic is still under the old layout: {legacy / slug}\n"
            "Literature review uses ongoing/ and archive/. Rename it:\n"
            f'  mv "{legacy}" "{legacy.parent / "ongoing"}"'
        )
    raise UsageError(f"workspace not found: {d}\nRun: academia-read init <topic>")
