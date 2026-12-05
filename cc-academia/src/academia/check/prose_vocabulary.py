"""Vocabulary check: flagged terms of the effective vocabulary (forbidden, caution, canonical, hyphenate,
collocation) in their scope, with their replacement."""

from __future__ import annotations

import re
from collections.abc import Callable

from academia.check.prose_state import State, part_of, strip_why
from academia.knowledge.load import expand_term

CLASS_SEVERITY = {
    "forbidden": "error",
    "spelling": "error",
    "hyphenate": "error",
    "collocation": "error",
    "caution": "warn",
    "canonical": "warn",
}
# English function words: a compound before one of these is not a modifier (grammar, not style data).
FUNCTION_WORDS = set(
    [
        "and",
        "or",
        "but",
        "nor",
        "of",
        "in",
        "on",
        "at",
        "to",
        "for",
        "from",
        "by",
        "with",
        "as",
        "than",
        "that",
        "which",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "being",
        "has",
        "have",
        "had",
        "the",
        "a",
        "an",
        "this",
        "these",
        "those",
        "its",
        "their",
        "it",
        "can",
        "may",
        "might",
        "will",
        "would",
        "should",
        "must",
        "not",
    ]
)
#: Words that follow a compound used as a noun ("the state of the art now includes"): adverbs and
#: finite verbs, so a before-noun compound is not a modifier there (grammar, not style data).
NOUN_FOLLOWERS = set(
    [
        "now",
        "also",
        "still",
        "often",
        "already",
        "remains",
        "remain",
        "includes",
        "include",
        "continues",
        "continue",
        "shows",
        "show",
        "stresses",
        "stress",
        "requires",
        "require",
        "limits",
        "limit",
        "rises",
        "rise",
        "drops",
        "drop",
        "moved",
        "moves",
        "changes",
        "change",
        "lies",
        "lie",
        "stands",
        "stand",
        "exceeds",
        "exceed",
    ]
)
MACHINE_WHEN = {
    "sentence-start",
    "before-noun",
    "noun-compound",
    "opener",
    "opener-run",
    "self-verb",
    "pair",
    "to-british",
    "to-american",
    "keep",
    "keep-ending",
}


def _in_scope(scope: str, ctx: dict) -> bool:
    """Scope tokens (resolve.SCOPES): ``all``, a part, ``caption``, ``prose`` or a genre role (the unit's
    ``role``, from its section heading); ``!<token>`` excludes."""
    if not scope or scope == "all":
        return True
    part = part_of(ctx["section"])
    role = ctx.get("role", "")
    tokens = [s.strip().lower() for s in scope.split(",")]

    def hit(t: str) -> bool:
        return (
            t == "all"
            or t == part
            or (t == "prose" and part != "caption")
            or (bool(role) and t == role)
        )

    if any(hit(t[1:]) for t in tokens if t.startswith("!")):
        return False
    wanted = [t for t in tokens if not t.startswith("!")]
    return not wanted or any(hit(t) for t in wanted)


def _defines(text: str, end: int, replacement: str) -> bool:
    """True at a definition site: the match is followed, within its noun phrase, by "(<replacement>)"."""
    if "$" in replacement:
        return False
    tail = text[end : end + 60]
    return bool(re.match(r"^[\w\s-]{0,30}\(\s*" + re.escape(replacement) + r"\s*\)", tail, re.A))


def vocabulary(u: dict, st: State, add: Callable) -> None:
    """Flag the vocabulary terms in unit (sentence or caption) ``u``."""
    for v in st.flagged:
        if not _in_scope(v["scope"], u):
            continue
        for m in v["re"].finditer(u["text"]):
            if v["when"] == "sentence-start" and m.start() != 0:
                break
            if v["when"] == "before-noun":
                nxt = re.match(r"^\s+([A-Za-z][\w-]*)", u["text"][m.end() :], re.A)
                after = nxt.group(1).lower() if nxt else ""
                if (
                    not after
                    or after in FUNCTION_WORDS
                    or after in NOUN_FOLLOWERS
                    or after.endswith("ly")
                    or f"{m.group(0).split()[-1].lower()} {after}" in st.noun_compounds
                ):
                    continue
            if v["replace"] and _defines(u["text"], m.end(), v["replace"]):
                continue
            repl = ""
            if v["replace"]:
                repl = " -> " + expand_term(m, v["replace"])
            cond = f" (when: {v['when']})" if v["when"] and v["when"] not in MACHINE_WHEN else ""
            add(
                u["line"],
                v["rule"],
                CLASS_SEVERITY[v["class"]],
                f'"{m.group(0)}"{repl} [{v["class"]}, {v["origin"]["kind"]}]{cond}: {strip_why(v["why"])}',
                u["raw"],
            )
