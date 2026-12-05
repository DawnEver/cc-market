"""Literature-review topic workspaces: create one, find one by slug, load its workspace.toml."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import rtoml

from academia.core.errors import UsageError
from academia.core.paths import legacy_workspaces_root, ongoing_root
from academia.read.models import (
    Concept,
    OutputSettings,
    QueryItem,
    QueryPlan,
    ResearchBrief,
    Workspace,
    ZoteroBinding,
)
from academia.read.schema import load_model

#: Stage directories every workspace starts with.
STAGES = ("search", "screening", "download", "handoff", "ingest", "reading", "notes", "export")
WORKSPACE_FILE = "workspace.toml"


def slug_of(topic: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", topic.lower()).strip("-")


def _without_none(value: Any) -> Any:
    """*value* with every ``None`` dropped: TOML has no null, and rtoml would write the string "null"."""
    if isinstance(value, dict):
        return {k: _without_none(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [_without_none(v) for v in value]
    return value


def toml_text(data: dict[str, Any]) -> str:
    return rtoml.dumps(_without_none(data))


def _skeletons(slug: str, topic: str, language: str) -> dict[str, str]:
    """The three workspace files as ``init`` writes them, each rendered from its schema (models.py)."""
    workspace = Workspace(
        workspace_id=slug,
        name=topic,
        created_at=datetime.now(UTC).isoformat(),
        output=OutputSettings(language=language),
        zotero=ZoteroBinding(collection_name=slug),
    )
    brief = ResearchBrief(
        original_request=topic,
        concepts=[Concept(concept_id="c01", role="must", term=topic)],
    )
    plan = QueryPlan(queries=[QueryItem(query_id="q01", expression="", enabled=False)])
    return {
        WORKSPACE_FILE: toml_text(workspace.to_dict()),
        "research_brief.toml": toml_text(brief.to_dict()),
        "queries.toml": toml_text(plan.to_dict()),
    }


def create_workspace(topic: str, *, language: str) -> tuple[Path, bool]:
    """Create the topic's workspace: stage directories plus workspace.toml and skeletons of
    research_brief.toml and queries.toml. ``(path, created)``; ``created`` is False when it
    already existed (left untouched)."""
    slug = slug_of(topic)
    ws_dir = ongoing_root("literature-review") / slug
    if ws_dir.exists():
        return ws_dir, False
    ws_dir.mkdir(parents=True, exist_ok=True)
    for sub in STAGES:
        (ws_dir / sub).mkdir(exist_ok=True)
    for name, text in _skeletons(slug, topic, language).items():
        (ws_dir / name).write_text(text, encoding="utf-8")
    return ws_dir, True


def load_workspace(topic_dir: Path) -> Workspace:
    """The workspace's settings; the defaults of :class:`Workspace` when it has no workspace.toml."""
    path = topic_dir / WORKSPACE_FILE
    if not path.is_file():
        return Workspace(workspace_id=topic_dir.name, name=topic_dir.name)
    return load_model(Workspace, path)


def topic_dir(slug: str) -> Path:
    """The workspace directory of a topic slug; UsageError naming the fix when it is missing or still
    under the old layout."""
    d = ongoing_root("literature-review") / slug
    if d.exists():
        return d
    legacy = legacy_workspaces_root("literature-review")
    if legacy is not None and (legacy / slug).exists():
        raise UsageError(
            f"this topic is still under the old layout: {legacy / slug} "
            "(literature review uses ongoing/ and archive/)",
            f'rename it: mv "{legacy}" "{legacy.parent / "ongoing"}"',
        )
    raise UsageError(f"workspace not found: {d}", "run `academia read init <topic>`")
