"""Read the fields of BibTeX entries (enough to identify a cited work, not to typeset it)."""

from __future__ import annotations

import re

_ENTRY = re.compile(r"@(\w+)\s*\{\s*([^,\s]*)\s*,", re.ASCII)
_FIELD = re.compile(r"(\w+)\s*=\s*", re.ASCII)


def _value(text: str, start: int) -> tuple[str, int]:
    """The field value beginning at *start* (braced, quoted or bare) and the index after it."""
    if start >= len(text):
        return "", start
    opener = text[start]
    if opener == "{":
        depth, i = 0, start
        while i < len(text):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    return text[start + 1 : i], i + 1
            i += 1
        return text[start + 1 :], len(text)
    if opener == '"':
        end = text.find('"', start + 1)
        end = len(text) if end < 0 else end
        return text[start + 1 : end], end + 1
    match = re.match(r"[^,}\s]+", text[start:])
    return (match.group(0), start + match.end()) if match else ("", start)


def bibtex_entries(text: str) -> list[dict[str, str]]:
    """Every entry of a .bib file as ``{"type", "key", <field>: <value>}``, field names lowercased.

    Braces inside a value are kept as written; ``@comment``, ``@string`` and
    ``@preamble`` are skipped.
    """
    entries: list[dict[str, str]] = []
    starts = list(_ENTRY.finditer(text))
    for n, head in enumerate(starts):
        kind = head.group(1).lower()
        if kind in ("comment", "string", "preamble"):
            continue
        end = starts[n + 1].start() if n + 1 < len(starts) else len(text)
        body = text[head.end() : end]
        entry = {"type": kind, "key": head.group(2)}
        pos = 0
        while (field := _FIELD.search(body, pos)) is not None:
            value, pos = _value(body, field.end())
            entry[field.group(1).lower()] = " ".join(value.split())
        entries.append(entry)
    return entries
