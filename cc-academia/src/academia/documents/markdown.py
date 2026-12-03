"""Markdown source to prose units, the Markdown side of ``documents.source``. Each line belongs to the nearest
preceding heading (``#``..``####``); a genre's role mapping (role -> section-heading names, from
``genres/<genre>/genre.toml [roles]``) turns that heading into a role token, which vocabulary and rule scopes
match. Mapping from LaTeX: ``\\section`` -> heading, ``\\cite`` -> an IEEE numeric group (``[3]``,
``[5]–[9], [12]``), ``thebibliography`` -> a References/Bibliography section, ``\\caption`` -> image alt
text, ``\\footnote`` -> ``[^id]``, display maths -> ``$$`` blocks, ``tabular`` -> pipe tables. Images and
table rows carry no prose; each list item is its own unit so a bullet and its sub-items never join."""

from __future__ import annotations

import re
from collections.abc import Iterator

from academia.documents.tex import _SPLIT, tokens, words

#: role -> section-heading names; the genre loader (academia.knowledge) supplies it.
RoleMap = dict[str, list[str]]

_HEADING = re.compile(r"^(#{1,4})\s+(.*?)\s*#*\s*$")
_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
_IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_TABLE = re.compile(r"^\s*\|")
_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")
_FENCE = re.compile(r"^\s*(```|~~~)")
_FOOTNOTE = re.compile(r"\[\^[^\]]+\](?!:)")
_CITE_ONE = r"\[\d+(?:\s*[-–,]\s*\d+)*\]"
#: A citation group: "[3]", "[5]–[9]", "[2]–[3], [5]–[9]" -> one citation, as one \cite{...} is.
_CITE = re.compile(rf"{_CITE_ONE}(?:\s*[-–,]\s*{_CITE_ONE})*")
_REFERENCES = {"references", "reference", "bibliography"}


def _norm(title: str) -> str:
    """A heading without its trailing parenthetical ("(<=250 words)"), case and spacing folded."""
    return re.sub(r"\s+", " ", re.sub(r"\s*\([^()]*\)\s*$", "", title)).strip().lower()


def heading_role(title: str, roles: RoleMap) -> str:
    """The role whose heading names include ``title``, else ""."""
    t = _norm(title)
    for role, names in roles.items():
        if any(_norm(n) == t for n in names):
            return role
    return ""


def _inline(s: str) -> str:
    """Markdown inline markup reduced to its text: images and footnote marks dropped, links to their label,
    emphasis and code marks removed; citation groups kept as written (``_views`` reads them)."""
    s = _IMAGE.sub(" ", s)
    s = _FOOTNOTE.sub("", s)
    s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"`[^`]*`", " ", s)
    s = re.sub(r"(\*\*|__|\*|_)(?=\S)(.+?)(?<=\S)\1", r"\2", s)
    return re.sub(r"\s+", " ", s).strip()


def _views(raw: str) -> dict:
    """The word (``text``) and token (``plain``) views of a unit: a citation group reads as one
    ``\\cite{}`` (X), and a list separator closing the unit (";", "; and", "; or") is dropped."""
    s = re.sub(r";(\s+(and|or))?\s*$", "", _CITE.sub(r"\\cite{}", raw))
    return {"text": words(s), "plain": tokens(s)}


def _scan(src: str) -> Iterator[tuple[int, str, str, str]]:
    """(line number, raw line, kind, section) per source line; kind is heading, code, display,
    display-end, references, table or text. The References section runs to the next heading of its
    level or above."""
    fenced = display = False
    section, refs_level = "", 0
    for i, raw in enumerate(src.splitlines(), 1):
        s = raw.strip()
        if _FENCE.match(raw):
            fenced = not fenced
            yield i, raw, "code", section
            continue
        if fenced:
            yield i, raw, "code", section
            continue
        if display:
            display = not s.endswith("$$")
            yield i, raw, "display" if display else "display-end", section
            continue
        if s.startswith("$$"):
            display = not (len(s) > 2 and s.endswith("$$"))
            yield i, raw, "display" if display else "display-end", section
            continue
        h = _HEADING.match(raw)
        if h:
            level = len(h.group(1))
            if refs_level and level <= refs_level:
                refs_level = 0
            if _norm(h.group(2)) in _REFERENCES:
                refs_level = level
            section = h.group(2)
            yield i, raw, "heading", section
            continue
        if refs_level:
            yield i, raw, "references", section
            continue
        yield i, raw, "table" if _TABLE.match(raw) else "text", section


def md_lines(src: str) -> list[dict]:
    """Prose-bearing lines [{line, s}]: headings, images, table rows, maths, code and references removed."""
    out = []
    for i, raw, kind, _ in _scan(src):
        if kind != "text":
            continue
        s = _IMAGE.sub(" ", raw)
        if s.strip():
            out.append({"line": i, "s": s})
    return out


def md_units(src: str, roles: RoleMap) -> list[dict]:
    """Sentences [{line, raw, text, plain, section, role, para}]; a list item or paragraph is split at sentence
    ends; ``para`` numbers the paragraph or list item."""
    out: list[dict] = []
    buf: list[tuple[int, str]] = []
    ctx = {"section": "", "role": ""}
    para = [0]

    def flush() -> None:
        if not buf:
            return
        para[0] += 1
        joined, starts = "", []
        for line, s in buf:
            starts.append((len(joined), line))
            joined += s + " "
        last, pieces = 0, []
        for m in _SPLIT.finditer(joined):
            pieces.append((last, joined[last : m.start()]))
            last = m.end()
        pieces.append((last, joined[last:]))
        for off, piece in pieces:
            raw = piece.strip()
            if not raw:
                continue
            at = off + len(piece) - len(piece.lstrip())
            line = max(ln for o, ln in starts if o <= at)
            out.append(
                {
                    "line": line,
                    "raw": raw,
                    **_views(raw),
                    **ctx,
                    "para": para[0],
                }
            )
        buf.clear()

    for i, raw, kind, section in _scan(src):
        if kind == "heading":
            flush()
            ctx = {"section": section, "role": heading_role(section, roles)}
            continue
        if kind != "text" or not raw.strip():
            flush()
            continue
        item = _ITEM.match(raw)
        if item:
            flush()
            raw = raw[item.end() :]
        s = _inline(raw)
        if s:
            buf.append((i, s))
        elif _IMAGE.search(raw):
            flush()
    flush()
    return out


def md_captions(src: str) -> list[dict]:
    """Captions [{line, raw, text, plain, section}]: the non-empty alt text of each image."""
    out = []
    for i, raw, kind, _ in _scan(src):
        if kind != "text":
            continue
        for m in _IMAGE.finditer(raw):
            cap = _inline(m.group(1))
            if cap:
                out.append(
                    {
                        "line": i,
                        "raw": cap,
                        **_views(cap),
                        "section": "caption",
                    }
                )
    return out


def md_table_rows(src: str) -> list[dict]:
    """Rows of pipe tables [{line, cells}]; the header rule row skipped."""
    out = []
    for i, raw, kind, _ in _scan(src):
        if kind != "table" or _TABLE_RULE.match(raw):
            continue
        cells = re.split(r"(?<!\\)\|", raw.strip().strip("|"))
        out.append({"line": i, "cells": [c.strip() for c in cells]})
    return out


def md_footnotes(src: str) -> list[int]:
    """Lines holding a footnote mark ``[^id]`` (not the footnote definition itself)."""
    return [i for i, raw, kind, _ in _scan(src) if kind == "text" and _FOOTNOTE.search(raw)]


def md_display_ends(src: str) -> list[int]:
    """Lines on which a ``$$`` display block ends."""
    return [i for i, _, kind, _ in _scan(src) if kind == "display-end"]
