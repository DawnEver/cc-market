"""The one Markdown grammar of cc-academia: block patterns (``HEADING``, ``ITEM``, ``IMAGE``, ``TABLE_ROW``,
``TABLE_RULE``, ``table_cells``) and the inline grammar (``inline_spans`` and its inverse ``inline_markup``),
read by the manuscript checks here and by the docx transcript (``documents.docx.transcript``).

Markdown source to prose units, the Markdown side of ``documents.source``. Each line belongs to the nearest
preceding heading (``#``..``######``); a genre's role mapping (role -> section-heading names, from
``genres/<genre>/genre.toml [roles]``) turns that heading into a role token, which vocabulary and rule scopes
match. Mapping from LaTeX: ``\\section`` -> heading, ``\\cite`` -> an IEEE numeric group (``[3]``,
``[5]–[9], [12]``), ``thebibliography`` -> a References/Bibliography section, ``\\caption`` -> image alt
text, ``\\footnote`` -> ``[^id]``, display maths -> ``$$`` blocks, ``tabular`` -> pipe tables. Images and
table rows carry no prose; each list item is its own unit so a bullet and its sub-items never join."""

from __future__ import annotations

import re
from collections.abc import Iterator

from academia.documents.sentences import split as split_sentences
from academia.documents.tex import tokens, words

#: role -> section-heading names; the genre loader (academia.knowledge) supplies it.
RoleMap = dict[str, list[str]]

HEADING = re.compile(r"^(#{1,6})\s+(.*?)(?:\s+#+)?\s*$")
ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
#: An image: group 1 the alt text, group 2 the path.
IMAGE = re.compile(r"!\[([^\]]*)\]\(([^)\s]*)\)")
TABLE_ROW = re.compile(r"^\s*\|")
TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")
_FENCE = re.compile(r"^\s*(```|~~~)")
#: An HTML comment (e.g. a docx round-trip anchor ``<!-- ccx7 -->``): invisible, never text.
COMMENT = re.compile(r"<!--.*?-->")
_FOOTNOTE = re.compile(r"\[\^[^\]]+\](?!:)")
_CITE_ONE = r"\[\d+(?:\s*[-–,]\s*\d+)*\]"
#: A citation group: "[3]", "[5]–[9]", "[2]–[3], [5]–[9]" -> one citation, as one \cite{...} is.
CITE = re.compile(rf"{_CITE_ONE}(?:\s*[-–,]\s*{_CITE_ONE})*")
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
    """Markdown inline markup reduced to its text (``inline_spans``): images, code and footnote marks
    dropped, links to their label, emphasis to its text, maths kept as ``$...$`` for the LaTeX views;
    citation groups kept as written (``_views`` reads them)."""
    parts = []
    for text, fmt in inline_spans(_FOOTNOTE.sub("", s)):
        if fmt == "code" or (isinstance(fmt, tuple) and fmt[0] == "image"):
            parts.append(" ")
        elif fmt in ("math", "display"):
            parts.append(f"${text}$")
        else:
            parts.append(text)
    return re.sub(r"\s+", " ", "".join(parts)).strip()


def _views(raw: str) -> dict:
    """The word (``text``) and token (``plain``) views of a unit: a citation group reads as one
    ``\\cite{}`` (X), and a list separator closing the unit (";", "; and", "; or") is dropped."""
    s = re.sub(r";(\s+(and|or))?\s*$", "", CITE.sub(r"\\cite{}", raw))
    return {"text": words(s), "plain": tokens(s)}


def _scan(src: str) -> Iterator[tuple[int, str, str, str]]:
    """(line number, raw line, kind, section) per source line; kind is heading, code, display,
    display-end, references, table or text. The References section runs to the next heading of its
    level or above."""
    fenced = display = False
    section, refs_level = "", 0
    for i, raw in enumerate(src.splitlines(), 1):
        raw = COMMENT.sub("", raw)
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
        h = HEADING.match(raw)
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
        yield i, raw, "table" if TABLE_ROW.match(raw) else "text", section


def md_lines(src: str) -> list[dict]:
    """Prose-bearing lines [{line, s}]: headings, images, table rows, maths, code and references removed."""
    out = []
    for i, raw, kind, _ in _scan(src):
        if kind != "text":
            continue
        s = IMAGE.sub(" ", raw)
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
        for off, piece in split_sentences(joined):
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
        item = ITEM.match(raw)
        if item:
            flush()
            raw = raw[item.end() :]
        s = _inline(raw)
        if s:
            buf.append((i, s))
        elif IMAGE.search(raw):
            flush()
    flush()
    return out


def md_captions(src: str) -> list[dict]:
    """Captions [{line, raw, text, plain, section}]: the non-empty alt text of each image."""
    out = []
    for i, raw, kind, _ in _scan(src):
        if kind != "text":
            continue
        for m in IMAGE.finditer(raw):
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
        if kind != "table" or TABLE_RULE.match(raw):
            continue
        out.append({"line": i, "cells": table_cells(raw)})
    return out


def md_footnotes(src: str) -> list[int]:
    """Lines holding a footnote mark ``[^id]`` (not the footnote definition itself)."""
    return [i for i, raw, kind, _ in _scan(src) if kind == "text" and _FOOTNOTE.search(raw)]


def md_display_ends(src: str) -> list[int]:
    """Lines on which a ``$$`` display block ends."""
    return [i for i, _, kind, _ in _scan(src) if kind == "display-end"]


# ------------------------------------------------------------------ inline grammar (shared with docx)

_SPAN = re.compile(
    r"\\(?P<esc>[!-/:-@\[-`{-~])"
    r"|!\[(?P<alt>[^\]]*)\]\((?P<src>[^)\s]*)\)"
    r"|\[(?P<label>(?:\\.|[^\]\\])*)\]\((?P<url>[^)]*)\)"
    r"|`(?P<code>(?:\\.|[^`\\])+)`"
    r"|\$\$(?P<display>(?:\\.|[^$\\])+)\$\$"
    r"|\$(?P<math>(?:\\.|[^$\\])+)\$"
    r"|==(?P<hl>.+?)=="
    r"|\*\*(?P<b>(?:\\.|[^*\\])+)\*\*"
    r"|(?<!\w)__(?P<b_>(?:\\.|[^_\\])+)__(?!\w)"
    r"|\*(?P<i>(?:\\.|[^*\\])+)\*"
    r"|(?<!\w)_(?P<i_>[^_\s\\](?:(?:\\.|[^_\\])*[^_\s\\])?)_(?!\w)"
)
#: A CommonMark backslash escape: a backslash before ASCII punctuation is that character.
_UNESCAPE = re.compile(r"\\([!-/:-@\[-`{-~])")
_ESCAPE = re.compile(r"[\\`*|$]|==|(?<!\w)_|_(?!\w)|!?\[(?=[^\]]*\]\()")
#: Inline formats: "" text, "b", "i", "code", "hl", "hl+b", "hl+i", "hl+code", "math" ($..$), "display"
#: ($$..$$), ("link", url), ("image", path). The markup of the wrapping ones:
_MARKUP = {
    "b": "**{}**",
    "i": "*{}*",
    "hl": "=={}==",
    "hl+b": "==**{}**==",
    "hl+i": "==*{}*==",
}


def inline_spans(text: str) -> list[tuple[str, object]]:
    """Inline Markdown -> [(text, format)], adjacent plain text merged. A backslash escapes a markup
    character; ``_``/``__`` emphasis only at word boundaries, so snake_case stays text; ``==x==`` is
    a highlight (``==**x**==`` highlight + bold)."""
    out: list[tuple[str, object]] = []

    def add(t: str, fmt: object) -> None:
        if not t:
            return
        if fmt == "" and out and out[-1][1] == "":
            out[-1] = (out[-1][0] + t, "")
        else:
            out.append((t, fmt))

    pos = 0
    for m in _SPAN.finditer(text):
        add(text[pos : m.start()], "")
        pos = m.end()
        g = m.groupdict()
        if g["esc"] is not None:
            add(g["esc"], "")
        elif g["src"] is not None:
            add(g["alt"] or " ", ("image", g["src"]))
        elif g["url"] is not None:
            add(_UNESCAPE.sub(r"\1", g["label"]), ("link", g["url"]))
        elif g["code"] is not None:
            add(_UNESCAPE.sub(r"\1", g["code"]), "code")
        elif g["display"] is not None:
            add(g["display"].strip(), "display")
        elif g["math"] is not None:
            add(g["math"].strip(), "math")
        elif g["hl"] is not None:
            sub = inline_spans(g["hl"])
            if len(sub) == 1 and sub[0][1] in ("b", "i", "code"):
                add(sub[0][0], "hl+" + sub[0][1])
            else:
                add("".join(t for t, _ in sub), "hl")
        elif g["b"] is not None or g["b_"] is not None:
            add(_UNESCAPE.sub(r"\1", g["b"] if g["b"] is not None else g["b_"]), "b")
        else:
            add(_UNESCAPE.sub(r"\1", g["i"] if g["i"] is not None else g["i_"]), "i")
    add(text[pos:], "")
    return out


def escape_inline(text: str) -> str:
    """Plain text -> Markdown that ``inline_spans`` reads back as the same plain text."""
    return _ESCAPE.sub(lambda m: "".join("\\" + c for c in m.group()), text)


def inline_markup(spans: list[tuple[str, object]]) -> str:
    """[(text, format)] -> inline Markdown; ``inline_spans`` is its inverse."""
    out = []
    for text, fmt in spans:
        if fmt == "":
            out.append(escape_inline(text))
        elif fmt in ("code", "hl+code"):
            code = "`" + re.sub(r"([\\`])", r"\\\1", text) + "`"
            out.append(f"=={code}==" if fmt == "hl+code" else code)
        elif fmt == "math":
            out.append(f"${text}$")
        elif fmt == "display":
            out.append(f"$${text}$$")
        elif isinstance(fmt, tuple) and fmt[0] == "link":
            out.append(f"[{escape_inline(text)}]({fmt[1]})")
        elif isinstance(fmt, tuple) and fmt[0] == "image":
            out.append(f"![{text}]({fmt[1]})")
        else:
            out.append(_MARKUP[fmt].format(escape_inline(text)))
    return "".join(out)


def table_cells(line: str) -> list[str]:
    """Cells of a pipe-table row, split on unescaped ``|`` (``\\|`` is a literal pipe)."""
    cells = re.split(r"(?<!\\)\|", line.strip().strip("|"))
    return [c.strip().replace("\\|", "|") for c in cells]
