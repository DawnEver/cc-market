"""Merge the knowledge sources a project names into one effective configuration.

Sources (common, genre, venue, field, preset, project) are parallel: none overrides another. Each item keeps
its provenance (file:line). An item written in a source that does not own it is a jurisdiction error
naming where it belongs. Layout and schemas: ``knowledge/README.md``.

CLI: ``academia write resolve [--project DIR] [--genre G] [--venue V] [--field F] [--preset P] [--json|--md|--criteria]``.
Exit codes: 0 ok, 1 jurisdiction errors, 2 usage error.
"""

from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field as _field
from pathlib import Path
from typing import Any

from academia.knowledge.jurisdiction import Loaded
from academia.knowledge.load import (
    FOLDER,
    PROJECT_DIR,
    Profile,
    conditions_of,
    genre_chain,
    knowledge_root,
    read_profile,
)


@dataclass
class Config:
    project: Path | None
    profile: Profile
    sources: list[dict]
    rules: dict[str, dict]
    criteria: dict[str, dict]
    dimensions: dict[str, dict]
    vocabulary: list[dict]
    templates: list[dict]
    data: dict[str, list[dict]]
    errors: list[str]
    #: Role -> section headings of the project's genre (parent roles, then the genre's own).
    roles: dict[str, list[str]] = _field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        def clean(o: Any) -> Any:
            if isinstance(o, Path):
                return str(o)
            if isinstance(o, dict):
                return {k: clean(v) for k, v in o.items()}
            if isinstance(o, list):
                return [clean(v) for v in o]
            if isinstance(o, Profile):
                return clean(o.__dict__)
            return o

        return clean(
            {
                "project": self.project,
                "profile": self.profile,
                "sources": self.sources,
                "rules": self.rules,
                "criteria": self.criteria,
                "dimensions": self.dimensions,
                "vocabulary": self.vocabulary,
                "templates": self.templates,
                "data": self.data,
                "errors": self.errors,
                "roles": self.roles,
            }
        )


def _sources(k: Path, profile: Profile, errors: list[str]) -> tuple[list[dict], dict[str, Any]]:
    """The knowledge sources a profile selects, in load order, and the genre roles."""
    sources = [{"kind": "common", "name": "common", "dir": k / "common"}]
    roles: dict[str, Any] = {}
    for g in profile.genre:
        chain, errs = genre_chain(k, g)
        errors.extend(errs)
        for name, spec in chain:
            sources.append({"kind": "genre", "name": name, "dir": k / "genres" / name})
            roles.update(spec.get("roles", {}))
    for kind in ("venue", "field", "preset"):
        sources += [
            {"kind": kind, "name": n, "dir": k / FOLDER[kind] / n} for n in profile.names(kind)
        ]
    return sources, roles


def resolve(
    project: Path | str | None = None,
    *,
    knowledge: Path | None = None,
    extra: dict[str, list[str]] | None = None,
) -> Config:
    """Effective configuration for a project root (or common plus ``extra`` sources when None).

    Stages: select the sources, load each one, add the project's files, merge
    the dimension values, then check every cross-reference.
    """
    k = Path(knowledge) if knowledge else knowledge_root()
    root = Path(project) if project else None
    profile = read_profile(root, k, extra)
    errors = list(profile.errors)
    sources, roles = _sources(k, profile, errors)
    loaded = Loaded(k, errors)
    for s in sources:
        loaded.add_source(s)
    if root:
        loaded.add_project(root, profile)
    loaded.add_profile_values(profile)
    dimensions = loaded.merge_dimensions()
    loaded.check_references()
    if root:
        sources.append({"kind": "project", "name": "project", "dir": root.joinpath(*PROJECT_DIR)})
    return Config(
        root,
        profile,
        sources,
        loaded.rules,
        loaded.criteria,
        dimensions,
        loaded.vocabulary,
        loaded.templates,
        loaded.data,
        errors,
        roles,
    )


def dim(cfg: Config, dim_id: str, used: set[str] | None = None) -> str:
    """Dimension value, or the default; ``used`` collects ids whose default applied."""
    d = cfg.dimensions.get(dim_id)
    if d is None:
        raise KeyError(f"unknown dimension {dim_id}")
    if d["default_used"] and used is not None:
        used.add(dim_id)
    return d["value"]


def defaults_note(used: set[str]) -> str:
    """One-line note listing the dimensions whose unset_default applied."""
    return f"default used: {', '.join(sorted(used))}" if used else ""


def source_list(cfg: Config) -> str:
    return ", ".join(
        s["kind"] if s["kind"] == s["name"] else f"{s['kind']}:{s['name']}" for s in cfg.sources
    )


def conditions_hold(cfg: Config, item: dict) -> bool:
    """Whether every dimension condition of the item's scope holds for the effective values."""
    for dim_id, op, value in conditions_of(item):
        cur = cfg.dimensions.get(dim_id, {}).get("value")
        if (cur == value) != (op == "="):
            return False
    return True
