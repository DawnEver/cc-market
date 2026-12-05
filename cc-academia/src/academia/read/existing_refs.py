"""The project's existing reference list: candidates it already cites never reach a screener unmarked."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from academia.core.errors import UsageError
from academia.read.models import ExistingReferences
from academia.read.search import normalize_doi, normalize_title


def known_keys(topic_dir: Path, refs: ExistingReferences) -> dict[str, str]:
    """``{"doi:<doi>" | "title:<title>": label}`` for every reference the brief names.

    A BibTeX entry contributes its DOI and its title, so a cited work without a
    DOI is still recognised; the label is the citation key.
    """
    from academia.documents.bibtex import bibtex_entries

    keys = {f"doi:{normalize_doi(doi)}": normalize_doi(doi) for doi in refs.dois if doi.strip()}
    for name in refs.bibtex:
        path = Path(name) if Path(name).is_absolute() else topic_dir / name
        if not path.is_file():
            raise UsageError(
                f"existing_references.bibtex: {path} not found",
                remedy="fix the path in research_brief.toml (relative to the workspace directory)",
            )
        for entry in bibtex_entries(path.read_text(encoding="utf-8")):
            label = entry["key"]
            if entry.get("doi"):
                keys[f"doi:{normalize_doi(entry['doi'])}"] = label
            if entry.get("title"):
                keys[f"title:{normalize_title(entry['title'])}"] = label
    return keys


def known_reference(row: dict[str, Any], keys: dict[str, str]) -> str:
    """The label of the reference *row* matches (DOI first, then title); ``""`` for a new paper."""
    doi = normalize_doi(row.get("doi"))
    if doi and f"doi:{doi}" in keys:
        return keys[f"doi:{doi}"]
    title = normalize_title(row.get("title"))
    return keys.get(f"title:{title}", "") if title else ""
