"""Every rule, criterion or dimension id the plugin's prose names resolves to an item some knowledge source
defines. resolve() checks the references inside one effective set; this guard covers the rest of the plugin
(skills, agents, docs, knowledge prose), where a retired id would otherwise send an agent to nothing."""

from __future__ import annotations

import re
from pathlib import Path

from academia.knowledge.resolve import REFERENCE, knowledge_root

PLUGIN = knowledge_root().parent
DEFINING = ("rules.tsv", "criteria.tsv", "dimensions.tsv")
#: Where ids are named for a reader. MAPPING.tsv is excluded: it records retired ids on purpose.
PROSE = ("skills", "agents", "claude-agents", "agy-skills", "docs", "knowledge", "hooks")
TOP = ("AGENTS.md", "README.md", "CLAUDE.md")
QUOTED = re.compile(r"`([a-z][\w-]*\.[a-z][\w.-]*\w)`", re.ASCII)
FILE_NAME = re.compile(r"\.(py|md|tsv|toml|json|tex|docx|pptx|txt|bib|png|pdf)$")


def defined_ids() -> set[str]:
    return {
        line.split("\t", 1)[0]
        for path in knowledge_root().rglob("*.tsv")
        if path.name in DEFINING
        for line in path.read_text(encoding="utf-8").splitlines()[1:]
        if line.strip()
    }


def named_ids(text: str, namespaces: set[str]) -> set[str]:
    """Ids a text names: ``related: <id>, ...``, ``rule <id>``, and a backquoted id in a known namespace."""
    out = {
        ref.strip()
        for listed, single in REFERENCE.findall(text)
        for ref in (listed or single).split(",")
    }
    out |= {
        ref
        for ref in QUOTED.findall(text)
        if ref.split(".", 1)[0] in namespaces and not FILE_NAME.search(ref)
    }
    return out


def prose_files() -> list[Path]:
    files = [PLUGIN / name for name in TOP if (PLUGIN / name).exists()]
    for name in PROSE:
        root = PLUGIN / name
        if root.is_dir():
            files += [
                p
                for p in root.rglob("*")
                if p.suffix in (".md", ".tsv", ".toml") and p.name != "MAPPING.tsv"
            ]
    return files


def test_the_scanner_finds_each_reference_form():
    text = "see rule sentence.gone; related: a.b, c.d; `sentence.xy` and `knowledge.md` and `zz.y`"
    assert named_ids(text, {"sentence"}) == {"sentence.gone", "a.b", "c.d", "sentence.xy"}


def test_every_id_named_anywhere_resolves():
    ids = defined_ids()
    namespaces = {i.split(".", 1)[0] for i in ids}
    dangling = sorted(
        f"{path.relative_to(PLUGIN).as_posix()}: {ref}"
        for path in prose_files()
        for ref in named_ids(path.read_text(encoding="utf-8"), namespaces) - ids
    )
    assert dangling == [], "point each at a live id (knowledge/MAPPING.tsv records retired ones)"
