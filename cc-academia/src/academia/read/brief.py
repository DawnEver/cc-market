"""The research brief (research_brief.toml): load and validate it."""

from __future__ import annotations

from pathlib import Path

from academia.core.errors import UsageError
from academia.read.models import KNOWN_REFERENCE_ACTIONS, ResearchBrief
from academia.read.schema import load_model

BRIEF_FILE = "research_brief.toml"
ROLES = ("must", "should", "context", "evidence", "exclude")


def validate_brief(brief: ResearchBrief) -> list[str]:
    """Every way *brief* breaks the schema's invariants; empty when it is sound."""
    errors = [
        f"{name} must not be empty"
        for name in ("original_request", "research_objective")
        if not getattr(brief, name).strip()
    ]
    ids = [c.concept_id for c in brief.concepts]
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    if duplicates:
        errors.append(f"concepts: duplicate concept_id values: {duplicates}")
    bad_roles = sorted({c.role for c in brief.concepts if c.role not in ROLES})
    if bad_roles:
        errors.append(f"concepts: role must be one of {', '.join(ROLES)}; got {bad_roles}")
    c = brief.constraints
    if c.year_from is not None and c.year_to is not None and c.year_from > c.year_to:
        errors.append("constraints: year_from must not exceed year_to")
    if brief.existing_references.action not in KNOWN_REFERENCE_ACTIONS:
        errors.append(
            "existing_references.action must be one of " + ", ".join(KNOWN_REFERENCE_ACTIONS)
        )
    return errors


def load_brief(topic_dir: Path) -> ResearchBrief:
    """The workspace's brief, validated; a UsageError naming the step when it is missing or unsound."""
    path = topic_dir / BRIEF_FILE
    if not path.is_file():
        raise UsageError(
            f"{path} not found", remedy="write it first (literature-review skill, step 01 define)"
        )
    brief = load_model(ResearchBrief, path)
    errors = validate_brief(brief)
    if errors:
        raise UsageError(
            f"{path} is invalid:\n  " + "\n  ".join(errors),
            remedy=f"fix the listed fields in {path.name} and rerun",
        )
    return brief
