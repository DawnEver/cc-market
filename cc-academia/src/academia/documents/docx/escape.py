"""The Markdown escape pair shared by `extract` (escape) and `render` (unescape).

`escape` backslash-escapes the characters the render tokeniser reads as markup; `unescape` undoes
any CommonMark backslash escape (a backslash before ASCII punctuation), so escapes typed by hand
(`\\_`, `\\#`) read back literally too.
"""

import re

MARKUP = "\\*|`"
ESCAPED = re.compile(r"\\([!-/:-@\[-`{-~])")


def escape(text: str) -> str:
    return "".join("\\" + c if c in MARKUP else c for c in text)


def unescape(text: str) -> str:
    return ESCAPED.sub(r"\1", text)
