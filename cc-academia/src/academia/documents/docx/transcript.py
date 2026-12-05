"""The docx transcript grammar, both directions: the line writers `extract` uses and the block
`parse` `render` uses. Markdown itself (headings, list items, images, pipe tables, inline spans and
escapes) is `documents.markdown`; this module adds only what is docx-specific -- the `ccxN` anchor
comments (`anchors`), header/footer lines and the transcript's own comment header.

A block is a line (heading, list item, paragraph, header/footer, image line) or a pipe table;
`<!-- ccxN -->` alone on a line anchors the block that follows (an empty paragraph or a table).
"""

import re

from academia.documents import markdown
from academia.documents.docx import anchors

_LEADING_ANCHOR = re.compile(rf"^{anchors.COMMENT}\s*(.*)$")
_LABELS = "|".join(re.escape(label) for label, _ in anchors.HEADER_FOOTER_KINDS)
_HEADER = re.compile(rf"^>\s*\*\*({_LABELS})\*\*\s*(?:{anchors.COMMENT})?\s*(.*)$")
_IMAGE_LINE = re.compile(rf"^\s*(?:{markdown.IMAGE.pattern}\s*)+$")
_COMMENT = re.compile(r"^<!--.*-->$")


# ------------------------------------------------------------------ writing


def title(name):
    """The transcript's opening comment lines."""
    return [
        f"<!-- academia docx extract transcript of: {name} -->",
        f"<!-- anchors: {anchors.PREFIX}N | do not delete anchor comments -->",
    ]


def header_line(label, aid, text):
    return f"> **{label}** {anchors.comment(aid)} {text}"


def heading_line(level, aid, text):
    return f"{'#' * level} {anchors.comment(aid)} {text}"


def list_line(level, ordered, aid, text):
    return f"{'  ' * level}{'1.' if ordered else '-'} {anchors.comment(aid)} {text}"


def paragraph_line(aid, text):
    return f"{anchors.comment(aid)} {text}"


def table_lines(rows):
    """Rows of cell markup (already escaped) -> pipe-table lines; the first row is the header."""
    if not rows:
        return []
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    out = ["| " + " | ".join(rows[0]) + " |", "|" + "---|" * width]
    return out + ["| " + " | ".join(r) + " |" for r in rows[1:]]


# ------------------------------------------------------------------ reading


def _anchored(text):
    """(anchor id or None, the text after a leading anchor comment)."""
    m = _LEADING_ANCHOR.match(text)
    return (m.group(1), m.group(2)) if m else (None, text)


def _table(lines):
    return [markdown.table_cells(ln) for ln in lines if not markdown.TABLE_RULE.match(ln)]


def parse(text):
    """The transcript -> blocks [{kind, anchor, text? level? rows? paths?}]; kind is empty, para,
    heading, list, header, table or image. Text stays inline Markdown (`markdown.inline_spans`)."""
    lines = text.splitlines()
    blocks = []
    pending = None
    i = 0
    while i < len(lines):
        line = lines[i].rstrip()
        i += 1
        if m := anchors.ONLY.match(line):
            pending = m.group(1)
            continue
        if not line.strip():
            if pending:
                blocks.append({"kind": "empty", "anchor": pending})
                pending = None
            continue
        if markdown.TABLE_ROW.match(line):
            rows = [line]
            while i < len(lines) and markdown.TABLE_ROW.match(lines[i]):
                rows.append(lines[i].rstrip())
                i += 1
            blocks.append({"kind": "table", "anchor": pending, "rows": _table(rows)})
            pending = None
            continue
        if m := _HEADER.match(line):
            blocks.append({"kind": "header", "anchor": m.group(2), "text": m.group(3)})
            continue
        if m := markdown.HEADING.match(line):
            aid, rest = _anchored(m.group(2))
            blocks.append(
                {"kind": "heading", "anchor": aid, "level": len(m.group(1)), "text": rest}
            )
            continue
        if m := markdown.ITEM.match(line):
            aid, rest = _anchored(line[m.end() :])
            blocks.append({"kind": "list", "anchor": aid, "text": rest})
            continue
        if not pending and _IMAGE_LINE.match(line):
            paths = [m.group(2) for m in markdown.IMAGE.finditer(line)]
            blocks.append({"kind": "image", "anchor": None, "paths": paths})
            continue
        aid, rest = _anchored(line)
        if aid:
            blocks.append({"kind": "para", "anchor": aid, "text": rest})
            continue
        if _COMMENT.match(line):
            continue  # metadata comment (the transcript header)
        blocks.append({"kind": "para", "anchor": pending, "text": line})
        pending = None
    if pending:
        blocks.append({"kind": "empty", "anchor": pending})
    return blocks
