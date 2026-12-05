"""Mechanics checks: semantic line breaks, caption openings (with caption vocabulary) and unit spacing."""

from __future__ import annotations

import re
from collections.abc import Callable

from academia.check.prose_state import State
from academia.check.prose_vocabulary import vocabulary
from academia.documents.source import Source
from academia.documents.tex import strip_code


def semantic_breaks(units: list[dict], st: State, add: Callable) -> None:
    """Two sentences starting on one source line."""
    sev = st.sev
    seen: dict[int, int] = {}
    for u in units:
        seen[u["line"]] = seen.get(u["line"], 0) + 1
    for line, n in seen.items():
        if n > 1:
            add(
                line,
                "mech.semantic-line-breaks",
                sev("mech.semantic-line-breaks"),
                f"{n} sentences start on this source line: one sentence per line",
                "",
            )


def caption_checks(caps: list[dict], st: State, add: Callable) -> None:
    """Vocabulary in caption scope, and the opening word."""
    cfg, sev = st.cfg, st.sev
    for c in caps:
        vocabulary(c, st, add)
        first = re.match(r"^\S+", c["plain"])
        if (
            first
            and (re.fullmatch(r"A|An|The", first.group(0)) or re.match(r"^[a-z]", first.group(0)))
            and "ieee.caption-opening" in cfg.rules
        ):
            add(
                c["line"],
                "ieee.caption-opening",
                sev("ieee.caption-opening"),
                f'caption opens with "{first.group(0)}": no A/An/The, capitalise the first word',
                c["raw"],
            )


def unit_spacing(doc: Source, st: State, add: Callable) -> None:
    """Unit and degree spacing, on the raw lines outside maths environments."""
    cfg, sev = st.cfg, st.sev
    for tl in doc.lines:
        line, s = tl["line"], strip_code(tl["s"])
        for unit in cfg.data["units"]:
            lt = re.escape(unit["latex"])
            if unit["spacing"] == "none":
                m = re.search(rf"(\d+(?:\.\d+)?)(\s+|\\,|~){lt}", s, re.A)
                if m:
                    add(
                        line,
                        "mech.unit-spacing",
                        sev("mech.unit-spacing"),
                        f'no space before {unit["latex"]}: "{m.group(0)}"',
                        s.strip(),
                    )
            elif "mech.unit-spacing" not in doc.skipped:
                for m in re.finditer(
                    rf"(?<![\w.])(\d+(?:\.\d+)?)( +|~|){lt}(?![A-Za-z0-9])", s, re.A
                ):
                    add(
                        line,
                        "mech.unit-spacing",
                        sev("mech.unit-spacing"),
                        f'"{m.group(0)}" -> "{m.group(1)}\\,{unit["latex"]}" (thin space between number and unit)',
                        s.strip(),
                    )
