"""The visible word count of a working-copy Markdown: what a reader of the rendered document sees.

Anchors and other HTML comments, heading and list markers, table rules and inline markup are not
words; a link counts by its label, never its URL. Counting uses core.text.word_count, the one
word-count definition of cc-academia. A word limit (e.g. jobs.ac.uk's 500 for an advert) is checked
against this count.
"""

from __future__ import annotations

import re

from academia.core import text as core_text
from academia.documents import markdown


def visible_text(md: str) -> str:
    """The text a reader sees, one line per block."""
    lines = []
    for raw in markdown.COMMENT.sub("", md).splitlines():
        s = raw.strip()
        if not s or markdown.TABLE_RULE.match(s):
            continue
        h = markdown.HEADING.match(s)
        if h:
            s = h.group(2)
        s = markdown.ITEM.sub("", s)
        cells = markdown.table_cells(s) if markdown.TABLE_ROW.match(s) else [s]
        line = " ".join(
            "".join(
                t
                for t, fmt in markdown.inline_spans(c)
                if not (isinstance(fmt, tuple) and fmt[0] == "image")
            )
            for c in cells
        )
        line = re.sub(r"\s+", " ", line).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def count(md: str) -> int:
    return core_text.word_count(visible_text(md))
