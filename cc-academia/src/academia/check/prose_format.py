"""Source-format checks on the parsed source: schedule sums, footnotes, IEEE number forms, abstract format,
abbreviations, citation groups and display paragraphs; each runs only when its rule is in the configuration."""

from __future__ import annotations

import re
from collections.abc import Callable
from itertools import pairwise

from academia.check import schedule
from academia.check.prose_state import State, part_of
from academia.documents.source import Source, citation_groups

#: Abbreviations IEEE allows undefined.
FREE_ABBREVIATIONS = {"IEEE", "SI", "AC", "DC"}
_ABBR = r"[A-Z][A-Za-z0-9]*[A-Z][A-Za-z0-9-]*"
#: Coordinate markers: citation groups on genuinely parallel clauses drop to info for the reviewer.
_PARALLEL = re.compile(r"\bboth\b.+\band\b|\brespectively\b", re.I | re.A)


def source_checks(src: str, doc: Source, st: State, add: Callable) -> None:
    """Checks on the parsed source: footnotes, citation groups, IEEE number forms, abstract format, abbreviations, display paragraphs."""
    cfg, D, sev = st.cfg, st.D, st.sev
    raw, code, units = src.splitlines(), doc.code, doc.units
    if "tutorial-proposal.schedule-sums" in cfg.rules:
        schedule.check(raw, add, sev, D("schedule.session-minutes"))
    if "ieee.no-footnotes" in cfg.rules:
        for i in doc.footnotes:
            add(
                i,
                "ieee.no-footnotes",
                sev("ieee.no-footnotes"),
                "footnote: move its content into the running text",
                raw[i - 1].strip(),
            )
    if "ieee.numbers" in cfg.rules:
        for u in units:
            for m in re.finditer(r"(?<![\w.])\.\d", u["text"], re.A):
                add(
                    u["line"],
                    "ieee.numbers",
                    sev("ieee.numbers"),
                    f'"{m.group(0)}": write a leading zero ("0{m.group(0)}")',
                    u["raw"],
                )
            for m in re.finditer(r"\bfrom\s+\d[\d.,]*\s*(?:-|--|–)\s*\d", u["text"], re.A):
                add(
                    u["line"],
                    "ieee.numbers",
                    sev("ieee.numbers"),
                    f'"{m.group(0)}": a range opened by "from" uses "to"',
                    u["raw"],
                )
    if "ieee.abstract-format" in cfg.rules:
        ab = [u for u in units if part_of(u["section"]) == "abstract"]
        for a, b in pairwise(ab):
            if any(not raw[k].strip() for k in range(a["line"], b["line"] - 1)):
                add(
                    b["line"],
                    "ieee.abstract-format",
                    sev("ieee.abstract-format"),
                    "the abstract has more than one paragraph: join it into one",
                    b["raw"],
                )
        wr = D("abstract.word-range")
        rng = re.fullmatch(r"(\d+)-(\d+)", wr or "")
        if ab and rng:
            n = sum(len([w for w in u["plain"].split(" ") if w]) for u in ab)
            lo, hi = int(rng.group(1)), int(rng.group(2))
            if not lo <= n <= hi:
                add(
                    ab[0]["line"],
                    "ieee.abstract-format",
                    sev("ieee.abstract-format"),
                    f"the abstract has {n} words; abstract.word-range is {wr}",
                    "",
                )
    if "ieee.abbreviations" in cfg.rules:
        body = [
            u
            for u in units
            if part_of(u["section"]) not in ("abstract", "title", "keywords", "caption")
        ]
        defined_at: dict[str, tuple[int, int]] = {}
        for k, u in enumerate(body):
            for m in re.finditer(rf"\(({_ABBR})s?\)", u["text"], re.A):
                defined_at.setdefault(m.group(1), (k, m.start()))
        for k, u in enumerate(body):
            for m in re.finditer(rf"(?<![\w(-])({_ABBR}?)s?(?![\w-])", u["text"], re.A):
                ab_ = m.group(1)
                d = defined_at.get(ab_)
                if ab_ in FREE_ABBREVIATIONS or not d or (k, m.start()) >= (d[0], d[1] - 1):
                    continue
                add(
                    u["line"],
                    "ieee.abbreviations",
                    sev("ieee.abbreviations"),
                    f'"{ab_}" is used before its definition later in this file: define it at first use',
                    u["raw"],
                )
    if "citation.one-group" in cfg.rules:
        for u in units:
            groups = citation_groups(u["raw"], doc.format)
            # Two groups are never both at the sentence end (adjacent ones merge into one group).
            if len(groups) < 2:
                continue
            parallel = _PARALLEL.search(u["text"])
            add(
                u["line"],
                "citation.one-group",
                "info" if parallel else sev("citation.one-group"),
                f"{len(groups)} citation groups in one sentence"
                + (
                    f' ("{parallel.group(0)}" reads as coordinate claims: keep them only if they are'
                    " truly parallel)"
                    if parallel
                    else ": a chained or catalogue sentence; state one synthesized claim with one"
                    " grouped citation at its end, or write two full linked sentences"
                ),
                u["raw"],
            )
    if "equation.paragraph-after-display" in cfg.rules:
        for i in doc.display_ends:  # 1-based: code[i] is the line after the display
            j = i
            while j < len(code) and not code[j].strip():
                j += 1
            if j > i and j < len(code) and re.match(r"\s*(where|with)\b", code[j], re.A):
                add(
                    j + 1,
                    "equation.paragraph-after-display",
                    sev("equation.paragraph-after-display"),
                    f'"{code[j].strip()[:20]}..." continues the equation: remove the blank line above it',
                    raw[j].strip(),
                )
