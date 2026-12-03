"""One manuscript source file, parsed into the format-agnostic views the checks read. The format is chosen by
file extension (``.md``/``.markdown`` -> Markdown, anything else LaTeX); each format has one parser module
(``documents.tex``, ``documents.markdown``) and the checks never look at the format again, except through
``skipped``: the checks the format cannot express, each with the reason, for the checker to report."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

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


_TEX_CITE_ONE = r"\\cite\w*\*?(?:\[[^\]]*\])*\{[^}]*\}"
#: A LaTeX citation group: one ``\\cite{...}``, or adjacent ones joined by spaces, "~" or commas.
_TEX_CITE = re.compile(rf"{_TEX_CITE_ONE}(?:[\s~,]*{_TEX_CITE_ONE})*")


def citation_groups(raw: str, fmt: str) -> list[tuple[int, int]]:
    """Spans of the citation groups in a unit's ``raw`` text, for ``fmt`` "markdown" or "latex"."""
    rx = markdown.CITE if fmt == "markdown" else _TEX_CITE
    return [m.span() for m in rx.finditer(raw)]


def default_files(d: Path | str) -> list[Path]:
    """Default manuscript files of a project: its .tex files (``tex.default_tex_files``), else the
    Markdown files in the directory."""
    d = Path(d)
    found = tex.default_tex_files(d)
    return found or sorted(p for p in d.iterdir() if p.is_file() and is_markdown(p))


def project_start(files: list[Path]) -> Path | None:
    """Where project discovery starts: the first named file's directory, else the working directory."""
    return files[0].resolve().parent if files else None
