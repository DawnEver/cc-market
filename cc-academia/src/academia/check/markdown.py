"""Markdown prose units for lint-prose. Each line belongs to the nearest preceding heading (``#``..``####``);
a genre's role mapping (role -> section-heading names, from ``genres/<genre>/genre.toml [roles]``) turns
that heading into a role token, which vocabulary and rule scopes match. Images and table rows carry no
prose; each list item is its own unit so a bullet and its sub-items never join into one sentence."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from academia.documents.tex import _SPLIT, tokens, words
from academia.knowledge.resolve import knowledge_root

#: role -> section-heading names; the genre loader (academia.knowledge) supplies it.
RoleMap = dict[str, list[str]]

_HEADING = re.compile(r"^(#{1,4})\s+(.*?)\s*#*\s*$")
_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_TABLE = re.compile(r"^\s*\|")
_FENCE = re.compile(r"^\s*(```|~~~)")


def genre_roles(root: Path | None) -> RoleMap:
    """The ``[roles]`` of the genre a project picks (``genre<TAB><name>`` in .academia/profile.tsv), else {}.
    Integration point: the genre loader in academia.knowledge owns this lookup; call it here once it lands."""
    prof = root / ".academia" / "profile.tsv" if root else None
    if not prof or not prof.is_file():
        return {}
    for row in prof.read_text(encoding="utf-8").splitlines():
        cells = row.split("\t")
        if len(cells) >= 2 and cells[0].strip() == "genre":
            toml = knowledge_root() / "genres" / cells[1].strip() / "genre.toml"
            if toml.is_file():
                return tomllib.loads(toml.read_text(encoding="utf-8")).get("roles", {})
    return {}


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
    """Markdown inline markup reduced to its text: images dropped, links to their label, emphasis and code marks removed."""
    s = _IMAGE.sub(" ", s)
    s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"`[^`]*`", " ", s)
    s = re.sub(r"(\*\*|__|\*|_)(?=\S)(.+?)(?<=\S)\1", r"\2", s)
    return re.sub(r"\s+", " ", s).strip()


def md_lines(src: str) -> list[dict]:
    """Prose-bearing lines [{line, s}]: headings, images, table rows and fenced code removed."""
    out, fenced = [], False
    for i, raw in enumerate(src.splitlines(), 1):
        if _FENCE.match(raw):
            fenced = not fenced
            continue
        if fenced or _HEADING.match(raw) or _TABLE.match(raw):
            continue
        s = _IMAGE.sub(" ", raw)
        if s.strip():
            out.append({"line": i, "s": s})
    return out


def md_units(src: str, roles: RoleMap) -> list[dict]:
    """Sentences [{line, raw, text, plain, section, role}]; a list item or paragraph is split at sentence ends."""
    out: list[dict] = []
    buf: list[tuple[int, str]] = []
    ctx = {"section": "", "role": ""}

    def flush() -> None:
        if not buf:
            return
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
                    "text": words(raw),
                    "plain": tokens(raw),
                    **ctx,
                }
            )
        buf.clear()

    fenced = False
    for i, raw in enumerate(src.splitlines(), 1):
        if _FENCE.match(raw):
            flush()
            fenced = not fenced
            continue
        if fenced:
            continue
        h = _HEADING.match(raw)
        if h:
            flush()
            ctx = {"section": h.group(2), "role": heading_role(h.group(2), roles)}
            continue
        if _TABLE.match(raw) or not raw.strip():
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
