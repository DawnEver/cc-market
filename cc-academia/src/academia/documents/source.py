"""One manuscript source file, parsed into the format-agnostic views the checks read. The format is chosen by
file extension (``.md``/``.markdown`` -> Markdown, anything else LaTeX); each format has one parser module
(``documents.tex``, ``documents.markdown``) and the checks never look at the format again, except through
``skipped``: the checks the format cannot express, each with the reason, for the checker to report."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from academia.core.errors import UsageError
from academia.documents import markdown, tex

MARKDOWN_SUFFIXES = (".md", ".markdown")

#: Rule id -> why Markdown cannot carry what the check looks for.
MARKDOWN_SKIPPED = {
    "mech.unit-spacing": "the thin space between number and unit (75\\,kW) is LaTeX markup with no "
    "Markdown form; only units that take no space are checked",
}

_DISPLAY_END = re.compile(r"\\end\{(equation|align|gather|multline|eqnarray)\*?\}|^\s*\\\]")


@dataclass
class Source:
    """Views of one file: ``units`` running-prose sentences [{line, raw, text, plain, section, role?}];
    ``captions`` (same shape, section "caption"); ``lines`` prose-bearing lines [{line, s}]; ``tables``
    rows [{line, cells}]; ``code`` the source lines with comments removed; ``footnotes`` and
    ``display_ends`` 1-based line numbers."""

    format: str
    units: list[dict]
    captions: list[dict]
    lines: list[dict]
    tables: list[dict]
    code: list[str]
    footnotes: list[int]
    display_ends: list[int]
    skipped: dict[str, str] = field(default_factory=dict)


def is_markdown(file: str | Path) -> bool:
    return str(file).lower().endswith(MARKDOWN_SUFFIXES)


def parse(src: str, file: str | Path, roles: markdown.RoleMap | None = None) -> Source:
    """Parse ``src`` by the extension of ``file``; ``roles`` maps Markdown headings to genre roles."""
    if is_markdown(file):
        return Source(
            "markdown",
            markdown.md_units(src, roles or {}),
            markdown.md_captions(src),
            markdown.md_lines(src),
            markdown.md_table_rows(src),
            src.splitlines(),
            markdown.md_footnotes(src),
            markdown.md_display_ends(src),
            dict(MARKDOWN_SKIPPED),
        )
    code = [tex.strip_comment(ln) for ln in src.splitlines()]
    return Source(
        "latex",
        tex.sentences(src),
        tex.captions(src),
        tex.text_lines(src),
        tex.table_rows(src),
        code,
        [i for i, ln in enumerate(code, 1) if re.search(r"\\footnote(?![A-Za-z])", ln)],
        [i for i, ln in enumerate(code, 1) if _DISPLAY_END.search(ln)],
    )


def citation_groups(raw: str, fmt: str) -> list[tuple[int, int]]:
    """Spans of the citation groups in a unit's ``raw`` text, for ``fmt`` "markdown" or "latex"."""
    rx = markdown.CITE if fmt == "markdown" else tex.CITE
    return [m.span() for m in rx.finditer(raw)]


@dataclass(frozen=True)
class Manuscript:
    """Where a manuscript is: ``root`` its directory, ``main`` the entry file (``main.tex``, or the one
    file named; ``None`` when a directory has no main.tex) and ``files`` the files the checks read."""

    root: Path
    main: Path | None
    files: list[Path]


def manuscript(target: Path | str) -> Manuscript:
    """The one discovery rule. A named file is the whole manuscript. A directory's entry is its
    ``main.tex``, else the ``main.tex`` of its single subdirectory holding one (several: UsageError
    listing them); the checked files are the ``.tex`` files of ``<root>/Sections`` if it exists, else
    of the root, else the root's Markdown files."""
    d = Path(target).resolve()
    if d.is_file():
        return Manuscript(d.parent, d, [d])
    main = d / "main.tex"
    if not main.is_file():
        found = sorted(c / "main.tex" for c in d.iterdir() if (c / "main.tex").is_file())
        if len(found) > 1:
            raise UsageError(
                "multiple main.tex found:\n  " + "\n  ".join(str(f.parent) for f in found),
                remedy="pass the project directory or main.tex you mean explicitly",
            )
        main = found[0] if found else None
    root = main.parent if main else d
    base = root / "Sections" if (root / "Sections").is_dir() else root
    files = sorted(p for p in base.iterdir() if p.is_file() and p.suffix == ".tex")
    files = files or sorted(p for p in root.iterdir() if p.is_file() and is_markdown(p))
    return Manuscript(root, main, files)


def project_start(files: list[Path]) -> Path | None:
    """Where project discovery starts: the first named file's directory, else the working directory."""
    return files[0].resolve().parent if files else None
