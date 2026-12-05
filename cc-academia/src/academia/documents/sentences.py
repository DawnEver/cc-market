"""Format-neutral sentence splitting shared by every manuscript parser (LaTeX, Markdown).

A sentence ends at ``.``, ``!`` or ``?`` followed by whitespace and the start of the next sentence: a capital
letter, a backslash command, or a protected span. A parser that hides spans the splitter must not look into
(inline maths) replaces each with a token starting with :data:`PROTECT`.
"""

from __future__ import annotations

import re

#: First character of a placeholder a parser substitutes for a protected span.
PROTECT = "\u0001"
_END = re.compile(rf"(?<=[.!?])\s+(?=[A-Z\\{PROTECT}])")


def split(text: str) -> list[tuple[int, str]]:
    """``(offset, piece)`` per sentence of ``text``; pieces keep their surrounding whitespace off the split
    points only (callers strip)."""
    pieces, last = [], 0
    for m in _END.finditer(text):
        pieces.append((last, text[last : m.start()]))
        last = m.end()
    pieces.append((last, text[last:]))
    return pieces
