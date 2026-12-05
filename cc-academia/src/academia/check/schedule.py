"""Tutorial schedule check (rule ``tutorial-proposal.schedule-sums``): minutes in a Markdown outline add up.

Run by ``lint-prose`` on Markdown sources when the rule is loaded."""

from __future__ import annotations

import re

CHECKS = ["schedule"]

_MIN = r"\((\d+)\s*min(?:utes)?\)"
_WORDNUM = {"one": 1, "two": 2, "three": 3, "four": 4}


def check(raw: list[str], add, sev, session: str = "none") -> None:
    """``tutorial-proposal.schedule-sums``: items sum to their part, parts to the stated teaching time,
    listed breaks to the stated breaks."""
    rule = "tutorial-proposal.schedule-sums"
    parts: list[dict] = []
    breaks: list[tuple[int, int]] = []
    stated = None
    for i, ln in enumerate(raw, 1):
        t = ln.strip()
        if m := re.search(r"(\d+)\s+minutes of teaching", t, re.I | re.A):
            b = re.search(r"\b(\w+)\s+(\d+)-min(?:ute)?\s+breaks?", t, re.I | re.A)
            word = b.group(1).lower() if b else ""
            n = _WORDNUM.get(word) or (int(word) if word.isdigit() else None)
            stated = (i, int(m.group(1)), n, int(b.group(2)) if b else None, t)
        elif m := re.search(r"\bPart\s*-?\s*(\d+)\b.*?" + _MIN, t, re.I | re.A):
            parts.append(
                {
                    "line": i,
                    "name": f"Part {m.group(1)}",
                    "min": int(m.group(2)),
                    "items": [],
                    "raw": t,
                }
            )
        elif m := re.match(r"[*_\s]*Break\b.*?" + _MIN, t, re.I | re.A):
            breaks.append((i, int(m.group(1))))
            parts.append(None)  # a break closes the current part
        elif parts and parts[-1] and (m := re.match(r"[-*+•]\s+.*?" + _MIN + r"[^()]*$", t, re.A)):
            parts[-1]["items"].append(int(m.group(1)))
    parts = [p for p in parts if p]
    for p in parts:
        if p["items"] and sum(p["items"]) != p["min"]:
            add(
                p["line"],
                rule,
                sev(rule),
                f"{p['name']} items sum to {sum(p['items'])} min but the part states {p['min']} min",
                p["raw"],
            )
    run = sum(p["min"] for p in parts) + sum(b for _, b in breaks)
    if parts and session.isdigit() and run != int(session):
        add(
            parts[0]["line"],
            rule,
            sev(rule),
            f"parts and breaks run {run} min; schedule.session-minutes is {session} min",
            parts[0]["raw"],
        )
    if not stated:
        return
    line, total, n, length, text = stated
    teach = sum(p["min"] for p in parts)
    if parts and teach != total:
        add(
            line,
            rule,
            sev(rule),
            f"parts sum to {teach} min but the text states {total} minutes of teaching "
            f"(with breaks the session runs {teach + sum(b for _, b in breaks)} min)",
            text,
        )
    if (
        n is not None
        and length is not None
        and (len(breaks) != n or any(b != length for _, b in breaks))
    ):
        listed = ", ".join(str(b) for _, b in breaks) or "none"
        add(
            line,
            rule,
            sev(rule),
            f"the text states {n} break(s) of {length} min; the outline lists {listed} min",
            text,
        )
