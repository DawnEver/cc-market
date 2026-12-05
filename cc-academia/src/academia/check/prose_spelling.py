"""Spelling-variant check: words spelled in the other variant (british or american) than spelling.variant."""

from __future__ import annotations

import re
from collections.abc import Callable

from academia.check.prose_state import State, strip_why
from academia.documents.tex import prose_only, text_lines
from academia.knowledge.load import compile_term, sub_term

#: Words next to "program(s)" that mark the computer sense, where IEEE keeps "program" in British text.
COMPUTER_SENSE = re.compile(
    r"\b(computer|software|CNC|PLC|NC|bending|machining|control|controller|simulation|code|"
    r"script|firmware|MATLAB|Python|run|runs|ran|execute[sd]?|compile[sd]?)\b",
    re.I | re.ASCII,
)


def foreign(word: str, variant: str, st: State) -> tuple[str, str] | None:
    """(suggestion, why) when ``word`` is the other variant's spelling, else None."""
    w = word.lower()
    hit = st.pairs[variant].get(w)
    if hit:
        return hit
    for v in st.morph[variant]:
        m = compile_term(v["term"]).search(w)
        if not m:
            continue
        base = m.group(1) + ("ize" if variant == "british" else "ise")
        if base in st.keep or any(base.endswith(k) for k in st.keep_end):
            continue
        body = v["term"][1 : v["term"].rindex("/")]
        return sub_term(re.compile(body, re.A), v["replace"], w), v["why"]
    return None


def _case_like(src: str, to: str) -> str:
    return to[0].upper() + to[1:] if src[0] == src[0].upper() else to


def _computer_sense(s: str, m: re.Match) -> bool:
    """True when "program(s)" at ``m`` is software: a computer word within two words either side."""
    if not m.group(0).lower().startswith("program"):
        return False
    before = " ".join(s[: m.start()].split()[-2:])
    after = " ".join(s[m.end() :].split()[:2])
    return bool(COMPUTER_SENSE.search(before) or COMPUTER_SENSE.search(after))


def spelling(src: str, variant: str, st: State, lines: list[dict] | None = None) -> list[dict]:
    """Spelling hits [{line, word, suggest, why}] for words not in ``variant`` (british|american);
    ``lines`` overrides the LaTeX prose lines (Markdown input)."""
    out = []
    for tl in text_lines(src) if lines is None else lines:
        s = prose_only(tl["s"])
        for m in re.finditer(r"[A-Za-z]+", s):
            f = foreign(m.group(0), variant, st)
            if f and not _computer_sense(s, m):
                out.append(
                    {
                        "line": tl["line"],
                        "word": m.group(0),
                        "suggest": _case_like(m.group(0), f[0]),
                        "why": f[1],
                    }
                )
    return out


def spelling_checks(src: str, lines: list[dict], st: State, add: Callable) -> None:
    """Add a hit per word not in spelling.variant (none disables the check)."""
    D, sev = st.D, st.sev
    variant = D("spelling.variant")
    if variant != "none":
        for h in spelling(src, variant, st, lines):
            add(
                h["line"],
                "mech.spelling-variant",
                sev("mech.spelling-variant"),
                f"{h['word']} -> {h['suggest']} ({variant}; {strip_why(h['why'])})",
                h["word"],
            )
