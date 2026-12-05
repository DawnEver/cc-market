"""Data-driven prose checks. Every word list, threshold and choice comes from the effective configuration
(vocabulary, dimensions, units); this module holds only the mechanisms. Each hit names the rule id it
enforces and a severity:

* error — must rules; forbidden, spelling, hyphenate and collocation vocabulary
* warn  — principle rules; caution and canonical vocabulary
* info  — process rules (e.g. semantic line breaks)

Hits are candidates: the reviewer confirms or dismisses each (review own). Command: ``academia write
lint-prose`` (cli/write.py).
"""

from __future__ import annotations

from pathlib import Path

from academia.check.prose_format import source_checks
from academia.check.prose_mechanics import caption_checks, semantic_breaks, unit_spacing
from academia.check.prose_sentences import sentence_checks
from academia.check.prose_spelling import spelling_checks
from academia.check.prose_state import State, prepare
from academia.core.errors import UsageError
from academia.documents.markdown import RoleMap
from academia.documents.source import Source, parse
from academia.knowledge.resolve import Config, resolve

CHECKS = [
    "vocabulary",
    "citation-groups",
    "spelling",
    "relative-clause",
    "semicolon-chain",
    "sentence-length",
    "short-run",
    "stub-after-long",
    "opener-run",
    "pronoun-run",
    "self-reference",
    "conclusion-tense",
    "subject-verb-comma",
    "compound-subject",
    "slash-list",
    "unit-spacing",
    "caption-opening",
    "semantic-breaks",
    "footnote",
    "number-format",
    "abstract-format",
    "abbreviation",
    "display-paragraph",
]
RANK = {"error": 3, "warn": 2, "info": 1}


def lint_source(
    src: str, file: str, st: State, roles: RoleMap | None = None, doc: Source | None = None
) -> list[dict]:
    """Lint one file's source with prepared state; returns hits. ``documents.source.parse`` reads it by
    extension (a ``.md`` file's units carry the genre role of their heading; ``roles``: role ->
    section-heading names); ``doc`` passes an already parsed source. Checks in ``doc.skipped`` do not run."""
    hits: list[dict] = []

    def add(line: int, rule: str, severity: str, message: str, text: str) -> None:
        hits.append(
            {
                "file": file,
                "line": line,
                "rule": rule,
                "severity": severity,
                "message": message,
                "text": text,
            }
        )

    doc = doc or parse(src, file, roles)
    sentence_checks(doc.units, st, add)
    semantic_breaks(doc.units, st, add)
    caption_checks(doc.captions, st, add)
    unit_spacing(doc, st, add)
    source_checks(src, doc, st, add)
    spelling_checks(src, doc.lines, st, add)
    order = {k: i for i, k in enumerate(st.cfg.rules)}
    return sorted(hits, key=lambda h: (h["line"], order.get(h["rule"], 10**9)))


def lint(
    src: str, file: str = "t.tex", project: Path | None = None, cfg: Config | None = None
) -> list[dict]:
    """Convenience: lint a source string against a project root (or common only)."""
    return lint_source(src, file, prepare(cfg or resolve(project)))


def lint_files(cfg: Config, files: list[Path], min_severity: str = "warn") -> dict:
    """Lint manuscript files against a resolved configuration: {defaults, skipped, formats, hits}; ``hits``
    keeps those at or above ``min_severity`` (error, warn or info); ``skipped`` names, per file, the rules its
    format cannot carry, and ``formats`` that file's format."""
    if min_severity not in RANK:
        raise UsageError(
            f"unknown severity {min_severity!r}", remedy="pass --min error, warn or info"
        )
    st = prepare(cfg)
    hits, skipped, formats = [], {}, {}
    for f in files:
        src = f.read_text(encoding="utf-8")
        doc = parse(src, f, cfg.roles)
        if doc.skipped:
            skipped[f.name], formats[f.name] = doc.skipped, doc.format.capitalize()
        hits += [
            h
            for h in lint_source(src, f.name, st, doc=doc)
            if RANK[h["severity"]] >= RANK[min_severity]
        ]
    return {"defaults": sorted(st.used), "skipped": skipped, "formats": formats, "hits": hits}
