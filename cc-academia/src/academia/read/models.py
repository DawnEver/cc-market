"""Data models of the literature-review workspace: each file's schema is defined here once."""

from __future__ import annotations

import dataclasses
import types
import typing
from dataclasses import asdict, dataclass, field
from functools import cache
from typing import Any, get_args, get_origin, get_type_hints

# ---------------------------------------------------------------------------
# Serialization base — typed round-trip across JSON boundaries
# ---------------------------------------------------------------------------


@cache
def _class_hints(cls: type) -> dict[str, Any]:
    """Resolved type hints per class, cached — from_dict runs per record."""
    return get_type_hints(cls)


def _coerce(tp: Any, value: Any):
    """Coerce a JSON value toward the annotated field type (best effort)."""
    origin = get_origin(tp)
    if origin in (typing.Union, types.UnionType):
        # Models only use `X | None`; coerce against the sole non-None member
        for arg in get_args(tp):
            if arg is not type(None):
                return _coerce(arg, value)
        return value
    if origin is list and isinstance(value, list):
        (sub,) = get_args(tp) or (Any,)
        return [_coerce(sub, v) for v in value]
    if dataclasses.is_dataclass(tp) and isinstance(value, dict):
        return tp.from_dict(value)  # type: ignore[union-attr]
    if tp is int and not isinstance(value, bool):
        try:
            return int(value)
        except (TypeError, ValueError):
            return value
    if tp is float:
        try:
            return float(value)
        except (TypeError, ValueError):
            return value
    return value


class Serde:
    """Mixin: tolerant dict round-trip for dataclass models.

    ``from_dict`` ignores unknown keys, applies field defaults for missing or
    null values, and rebuilds nested dataclasses (including inside lists).
    """

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)  # type: ignore[call-overload]

    @classmethod
    def from_dict(cls, data: dict[str, Any]):
        hints = _class_hints(cls)
        kwargs: dict[str, Any] = {}
        missing: list[str] = []
        for f in dataclasses.fields(cls):
            # type: ignore[arg-type]
            if f.name not in data or data[f.name] is None:
                # Let the field default apply; required fields have none
                if f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING:
                    missing.append(f.name)
                continue
            kwargs[f.name] = _coerce(hints.get(f.name, Any), data[f.name])
        if missing:
            raise ValueError(
                f"{cls.__name__}.from_dict: required field(s) missing or null: "
                + ", ".join(missing)
            )
        return cls(**kwargs)


# ---------------------------------------------------------------------------
# Workspace (workspace.toml)
# ---------------------------------------------------------------------------


@dataclass
class ZoteroBinding(Serde):
    """The one shared Zotero collection a workspace's papers go to.

    Names are not unique in Zotero, so ``collection_key`` wins when set; the
    workspace's own identity there is its tag set plus ``zotero_registry.jsonl``.
    """

    collection_key: str = ""
    collection_name: str = ""
    tags: list[str] = field(default_factory=list)


@dataclass
class OutputSettings(Serde):
    #: BCP 47 tag of every human-readable artifact; keys, enums, titles,
    #: authors and DOIs never change language.
    language: str = "en"


@dataclass
class Workspace(Serde):
    workspace_id: str = ""
    name: str = ""
    created_at: str = ""
    # OpenAlex, not IEEE: it is the only source that both searches and enriches,
    # it needs no session, and its CC0 licence is what the accumulating store is
    # built on. IEEE is a supplement — its search endpoint ignores its own
    # payload and answers with front matter, and its records carry neither
    # affiliations nor index terms — so a workspace that defaults to IEEE alone
    # can return no candidates for reasons unrelated to the literature.
    providers: list[str] = field(default_factory=lambda: ["openalex"])
    output: OutputSettings = field(default_factory=OutputSettings)
    zotero: ZoteroBinding = field(default_factory=ZoteroBinding)


# ---------------------------------------------------------------------------
# Research Brief (research_brief.toml)
# ---------------------------------------------------------------------------


@dataclass
class Concept(Serde):
    concept_id: str
    role: str  # must | should | context | evidence | exclude
    term: str
    synonyms: list[str] = field(default_factory=list)
    rationale: str = ""
    source: str = "user"
    selected: bool = True


@dataclass
class Constraints(Serde):
    """The review's search bounds: the one place a year range is stated.

    A query in queries.toml may narrow one of these for itself; nothing else
    sets them.
    """

    year_from: int | None = None
    year_to: int | None = None
    content_types: list[str] = field(default_factory=list)
    preferred_venues: list[str] = field(default_factory=list)


#: What the search does with a candidate the project already cites.
KNOWN_REFERENCE_ACTIONS = ("drop", "mark")


@dataclass
class ExistingReferences(Serde):
    """Papers the project already cites, so screening never re-judges them.

    ``bibtex`` paths are relative to the workspace directory (or absolute).
    ``drop`` keeps them out of the screening packets (listed in
    ``search/known_references.jsonl``); ``mark`` keeps them in, flagged
    ``known_reference``.
    """

    dois: list[str] = field(default_factory=list)
    bibtex: list[str] = field(default_factory=list)
    action: str = "drop"


@dataclass
class ResearchBrief(Serde):
    original_request: str = ""
    research_objective: str = ""
    inclusion_criteria: list[str] = field(default_factory=list)
    exclusion_criteria: list[str] = field(default_factory=list)
    constraints: Constraints = field(default_factory=Constraints)
    concepts: list[Concept] = field(default_factory=list)
    existing_references: ExistingReferences = field(default_factory=ExistingReferences)


# ---------------------------------------------------------------------------
# Query plan (queries.toml)
# ---------------------------------------------------------------------------


@dataclass
class QueryItem(Serde):
    """One Boolean query, run against every provider of the search.

    ``year_from`` / ``year_to`` / ``content_types`` / ``sort`` narrow the
    brief's constraints for this query only; unset means the brief's value.
    """

    query_id: str
    expression: str
    purpose: str = ""
    enabled: bool = True
    concept_ids: list[str] = field(default_factory=list)
    year_from: int | None = None
    year_to: int | None = None
    content_types: list[str] | None = None
    sort: str | None = None


@dataclass
class QueryPlan(Serde):
    queries: list[QueryItem] = field(default_factory=list)


#: Fields these files no longer have (dotted for nested tables). Loading a file
#: that still carries one stops with the repair command; `academia-read repair`
#: rewrites it once (read/repair.py, migrate_files).
RETIRED_FIELDS: dict[str, tuple[str, ...]] = {
    "workspace.toml": (
        "defaults",
        "description",
        "lenses",
        "pdf_store",
        "parent",
        "zotero.group_id",
        "zotero.sync_notes",
        "zotero.sync_attachments",
    ),
    "research_brief.toml": ("approval", "status"),
    "queries.toml": ("approval", "brief_ref", "constraints"),
}


def retired_fields(file_name: str, data: dict[str, Any]) -> list[str]:
    """The retired fields *data* (the content of *file_name*) still carries."""
    found = []
    for dotted in RETIRED_FIELDS.get(file_name, ()):
        table: Any = data
        *parents, leaf = dotted.split(".")
        for key in parents:
            table = table.get(key) if isinstance(table, dict) else None
        if isinstance(table, dict) and leaf in table:
            found.append(dotted)
    return found


# ---------------------------------------------------------------------------
# Candidate & Screening
# ---------------------------------------------------------------------------


@dataclass
class Candidate(Serde):
    candidate_id: str
    source_provider: str
    title: str
    abstract: str = ""
    doi: str = ""
    authors: list[str] = field(default_factory=list)
    venue: str = ""
    publication_year: int | None = None
    content_type: str = ""
    keywords: list[str] = field(default_factory=list)
    citation_count: int = 0
    html_url: str = ""
    pdf_url: str = ""
    provider_raw: dict[str, Any] = field(default_factory=dict)
    query_id: str = ""
    page: int = 1
    rank: int = 0
    search_expression: str = ""


@dataclass
class ScreeningDecision(Serde):
    candidate_id: str
    decision: str  # include | maybe | exclude
    confidence: float = 0.0
    inclusion_reasons: list[str] = field(default_factory=list)
    exclusion_reasons: list[str] = field(default_factory=list)
    uncertainties: list[str] = field(default_factory=list)
    abstract_available: bool = True
    download_priority: str = "medium"  # none | low | medium | high


# ---------------------------------------------------------------------------
# Paper Card (deep reading output)
# ---------------------------------------------------------------------------


@dataclass
class Evidence(Serde):
    claim: str
    source: str = ""  # path to markdown file
    locator: str = ""  # e.g. "Fig. 8, Table II"


@dataclass
class ResearchUse(Serde):
    type: str  # adapt | compare | baseline | cite | discard
    note: str = ""


@dataclass
class PaperCard(Serde):
    candidate_id: str
    title: str
    verdict: str = "targeted-read"  # deep-read | targeted-read | archive
    confidence: float = 0.0
    one_sentence: str = ""
    technical_core: list[str] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    research_use: list[ResearchUse] = field(default_factory=list)
    next_action: str = ""
    open_questions: list[str] = field(default_factory=list)
