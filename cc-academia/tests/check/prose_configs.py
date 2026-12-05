"""Shared lint-prose test configurations (common, preset, a full IEEE project) and hit helpers; tests/check/conftest.py
removes the temporary projects at the end of the session."""

from __future__ import annotations

from academia.check.prose import lint_source
from academia.check.prose_state import prepare
from academia.knowledge.resolve import resolve
from knowledge_tree import PRESET_ID, profile, tmp_tree, tsv

COMMON = resolve(None)
#: Temporary project roots; tests/check/conftest.py removes them at session end.
DIRS = []


def project(rows, files=None):
    d = tmp_tree({".academia/profile.tsv": profile(rows), **(files or {})})
    DIRS.append(d)
    return d


PRESET = resolve(project([["preset", PRESET_ID]]))
FULL = resolve(
    project(
        [
            ["venue", "ieee"],
            ["venue", "iemdc-2027"],
            ["field", "electrical-machine-design"],
            ["field", "power-electronics-drives"],
            ["preset", PRESET_ID],
            ["dimension", "spelling.variant", "british", "ruling"],
        ],
        {
            ".academia/vocabulary.tsv": tsv(
                [
                    ["term", "class", "replace", "when", "why", "source", "scope"],
                    [
                        "/\\bcogging\\b/i",
                        "canonical",
                        "detent",
                        "",
                        "terms.one-canonical: project ruling",
                        "project",
                        "all",
                    ],
                    [
                        "/\\bend ring\\b/i",
                        "canonical",
                        "short-circuit ring",
                        "",
                        "terms.one-canonical: project ruling",
                        "project",
                        "caption",
                    ],
                    [
                        "/\\bdual three-phase machine\\b/i",
                        "caution",
                        "DTP",
                        "after its definition",
                        "terms.one-canonical: project ruling",
                        "project",
                        "all",
                    ],
                    [
                        "measured + simulated",
                        "phrase",
                        "",
                        "legend",
                        "project ruling",
                        "project",
                        "caption",
                    ],
                ]
            )
        },
    )
)


def hits(src, cfg=COMMON):
    return lint_source(src, "t.tex", prepare(cfg))


def ids(src, cfg=COMMON):
    return [h["rule"] for h in hits(src, cfg)]


def has(src, rid, cfg=COMMON):
    return rid in ids(src, cfg)
