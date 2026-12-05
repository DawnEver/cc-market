"""Sentence checks, unit by unit: length, stubs and short runs, relative clauses, semicolon chains,
contrast joins, opener and pronoun runs, self-reference, conclusion tense, subject-verb agreement and
slash lists; each sentence's vocabulary is checked in the same pass."""

from __future__ import annotations

import re
from collections.abc import Callable

from academia.check.prose_state import State
from academia.check.prose_vocabulary import vocabulary

DETERMINERS = set(
    [
        "the",
        "a",
        "an",
        "its",
        "their",
        "this",
        "these",
        "those",
        "each",
        "most",
        "all",
        "some",
        "both",
        "more",
        "no",
        "every",
    ]
)
#: A restrictive relative clause on a noun; a comma-introduced "which" is the nonrestrictive tail.
RESTRICTIVE = re.compile(r"\b(that|who|whose)\b|(?<!,)(?<!, )\bwhich\b", re.I | re.A)
PRONOUNS = re.compile(r"^(Its|It|Their|They|This|These|Both)\b", re.A)


def _starts_with_connective(plain: str, connectives: list[str]) -> bool:
    return any(plain.startswith(c + ",") or plain.startswith(c + " ") for c in connectives)


def _drop_opener(plain: str, st: State) -> str:
    """Strip a leading opener ("In the X," / "First,") so the grammatical subject comes first."""
    opener = any(r.search(plain) for r in st.opener_re) or _starts_with_connective(
        plain, st.connectives
    )
    i = plain.find(",")
    return plain[i + 1 :].strip() if opener and i >= 0 else plain


def sentence_checks(units: list[dict], st: State, add: Callable) -> None:
    """Add the sentence-check hits (and vocabulary hits) of ``units``."""
    cfg, D, sev = st.cfg, st.D, st.sev
    max_w, min_w, run_n = (
        int(D("sentence.max-words")),
        int(D("sentence.min-words")),
        int(D("sentence.short-run")),
    )
    max_open = int(D("opener.max-run"))
    relative = D("sentence.relative-clause")
    avoid = D("connective.avoid")
    contrast = D("connective.contrast")
    avoid_fix = (
        " or ".join(f"use '{c.strip()}'" for c in contrast.split(","))
        if contrast != "none"
        else "give each side its own sentence"
    )
    stub_w, stub_after = int(D("sentence.stub-words")), int(D("sentence.stub-after"))
    avoid_re = (
        re.compile(
            r"\b(" + "|".join(re.escape(x.strip()) for x in avoid.split(",")) + r")\b", re.I | re.A
        )
        if avoid != "none"
        else None
    )
    self_ref = D("self-reference").replace("-", " ")
    #: Document names in subject position; "either" allows "this paper" or the name of the format.
    self_names = [
        o.replace("-", " ")
        for o in cfg.dimensions["self-reference"]["options"].split(",")
        if o.startswith("this-")
    ]
    allowed = (
        {"this paper", "this digest", "this letter", "this article"}
        if self_ref == "either"
        else {self_ref}
    )
    tense = D("conclusion.tense")
    verbs = "|".join(st.self_verbs)

    prev_open, prev_pron, short_run, section = 0, "", 0, None
    prev_len, prev_para = 0, None
    for u in units:
        if u["section"] != section:
            # Runs are within one section: a new heading (or list section) starts afresh.
            prev_open, prev_pron, short_run, section = 0, "", 0, u["section"]
        w = [t for t in u["plain"].split(" ") if t]
        if u.get("para") != prev_para:
            prev_len, prev_para = 0, u.get("para")
        if prev_len > stub_after and len(w) < stub_w:
            add(
                u["line"],
                "sentence.no-stub-after-long",
                sev("sentence.no-stub-after-long"),
                f"{len(w)}-word stub after a {prev_len}-word sentence (likely a mechanical split): "
                "rewrite the pair so each sentence carries a linked claim (fold the stub into a "
                "subordinate or purpose clause of the long one)",
                u["raw"],
            )
        prev_len = len(w)
        vocabulary(u, st, add)
        if relative == "forbid" and re.search(r",\s*which\b", u["text"], re.I | re.A):
            add(
                u["line"],
                "sentence.relative-clause",
                sev("sentence.relative-clause"),
                '", which" tail: give the fact its own sentence (sentence.relative-clause = forbid)',
                u["raw"],
            )
        if relative != "allow":
            rm = RESTRICTIVE.search(u["text"])
            if rm and relative == "forbid":
                add(
                    u["line"],
                    "sentence.relative-clause",
                    sev("sentence.relative-clause"),
                    f'"{rm.group(0)}" clause on a noun: use an adjective, a prepositional phrase '
                    f"or a separate sentence (sentence.relative-clause = {relative})",
                    u["raw"],
                )
            elif rm:
                add(
                    u["line"],
                    "sentence.relative-clause",
                    "info",
                    f'"{rm.group(0)}" clause on a noun: keep it only if it identifies which noun is meant; '
                    f"otherwise use an adjective or a prepositional phrase (sentence.relative-clause = {relative})",
                    u["raw"],
                )
        if ";" in u["plain"]:
            add(
                u["line"],
                "sentence.no-semicolon-chain",
                sev("sentence.no-semicolon-chain"),
                "semicolon chain: give each step its own sentence",
                u["raw"],
            )
        if avoid_re:
            for am in avoid_re.finditer(u["text"]):
                add(
                    u["line"],
                    "sentence.no-contrast-join",
                    sev("sentence.no-contrast-join"),
                    f'"{am.group(0)}" is in connective.avoid ({avoid}): {avoid_fix} (connective.contrast)',
                    u["raw"],
                )
        if len(w) > max_w:
            add(
                u["line"],
                "sentence.max-words",
                sev("sentence.max-words"),
                f"{len(w)} words > {max_w}: rewrite it (subordinate clause, 'Although ...', purpose "
                "clause) so every resulting sentence carries a linked claim; never leave a terse stub",
                u["raw"],
            )
        short_run = short_run + 1 if len(w) < min_w else 0
        if short_run == run_n:
            add(
                u["line"],
                "sentence.short-run",
                sev("sentence.short-run"),
                f"{run_n} short sentence(s) in a row (< {min_w} words): merge or connect them",
                u["raw"],
            )
        decorated = (
            any(r.search(u["plain"]) for r in st.opener_re)
            and not _starts_with_connective(u["plain"], st.connectives)
            and "," in " ".join(w[:14])
        )
        prev_open = prev_open + 1 if decorated else 0
        if prev_open > max_open:
            add(
                u["line"],
                "sentence.opener-variety",
                sev("sentence.opener-variety"),
                f"{prev_open} phrase-plus-comma openings in a row (max {max_open})",
                u["raw"],
            )
        pm = PRONOUNS.match(u["plain"])
        pron = pm.group(0) if pm else ""
        if pron and pron == prev_pron:
            add(
                u["line"],
                "sentence.no-pronoun-run",
                sev("sentence.no-pronoun-run"),
                f'run of "{pron} ..." openers',
                u["raw"],
            )
        prev_pron = pron
        # Self-reference: another document name in subject position (sentence start).
        sm = re.match(r"^This (paper|article|work|study|digest|letter)\b", u["plain"], re.A)
        if sm and f"this {sm.group(1)}" not in allowed and f"this {sm.group(1)}" in self_names:
            want = " or ".join(f'"{re.sub("^t", "T", a, count=1)}"' for a in sorted(allowed))
            add(
                u["line"],
                "self-reference",
                sev("self-reference"),
                f'"This {sm.group(1)}" -> {want} (self-reference = {self_ref.replace(" ", "-")})',
                u["raw"],
            )
        if re.match(r"^Conclusion", u["section"], re.I) and verbs:
            if tense == "present-perfect" and re.search(
                rf"\bThis (paper|study|work|article|digest) ({verbs})\b", u["plain"], re.A
            ):
                add(
                    u["line"],
                    "conclusion.tense",
                    sev("conclusion.tense"),
                    'conclusion: "This paper has <verb>" (conclusion.tense = present-perfect)',
                    u["raw"],
                )
            if tense == "past" and re.search(
                rf"\bThis (paper|study|work|article|digest) has ({verbs})\b", u["plain"], re.A
            ):
                add(
                    u["line"],
                    "conclusion.tense",
                    sev("conclusion.tense"),
                    'conclusion: "This paper <past verb>" (conclusion.tense = past)',
                    u["raw"],
                )
        # Single comma between subject and verb.
        body = _drop_opener(u["plain"], st)
        sv = re.match(
            r"^([^,]+?\w\)?),\s+(is|are|was|were|has|have|had|can|will|would|might|may|should|must)\b",
            body,
            re.A,
        )
        if sv and not re.search(
            r"\b(which|who|whose|that|when|where|if|because|although|while)\b",
            sv.group(1),
            re.I | re.A,
        ):
            tail = " ".join(sv.group(1).split(" ")[-3:])
            add(
                u["line"],
                "grammar.subject-verb-comma",
                sev("grammar.subject-verb-comma"),
                f'single comma between subject and verb: "{tail}, {sv.group(2)}"',
                u["raw"],
            )
        # Compound subject with a singular verb.
        if not re.match(r"^(Both|Each|Every|Either|Neither)\b", body, re.A):
            toks = body.split(" ")
            for i in range(len(toks) - 1):
                t = toks[i]
                if re.fullmatch(r"are|were|have|can|could|may|might|will|would|should|must", t):
                    break
                # A verb-like token: is/has/was, or an -s word followed by a determiner or quantifier.
                singular = re.fullmatch(r"is|has|was", t) is not None or (
                    re.fullmatch(r"[a-z]{3,}s", t) is not None
                    and not t.endswith("ss")
                    and toks[i + 1] in DETERMINERS
                )
                if singular and i > 0 and toks[i - 1] == "and":
                    break
                if singular:
                    span = " ".join(toks[:i])
                    if (
                        re.search(r"\band\b", span)
                        and "," not in span
                        and not re.search(r"\bbetween\b", span)
                        and not re.match(r"^(Th(is|e) (paper|study|work))", span)
                    ):
                        head = " ".join(span.split(" ")[:6])
                        add(
                            u["line"],
                            "grammar.compound-subject-agreement",
                            sev("grammar.compound-subject-agreement"),
                            f'compound subject "{head} ..." with singular verb "{t}"',
                            u["raw"],
                        )
                    break
        # Slash-joined word lists.
        for m in re.finditer(
            r"(?<![\w/])([A-Za-z][\w-]*(?:/[A-Za-z][\w-]*)+)(?![\w/])", u["text"], re.A
        ):
            parts = m.group(1).split("/")
            if all(x in st.unit_symbols for x in parts):
                continue
            if m.group(1) not in st.slash_units and not m.group(1).startswith("http"):
                add(
                    u["line"],
                    "mech.no-slash-list",
                    sev("mech.no-slash-list"),
                    f'slash list "{m.group(1)}": write it out with "and" or "or"',
                    u["raw"],
                )
