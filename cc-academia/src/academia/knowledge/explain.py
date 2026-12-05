"""Render an effective configuration for people and agents: the Markdown view, the review
criteria, the per-scope context index and the full record of one item (``explain <id>``).
"""

from __future__ import annotations

import re

from academia.core.errors import UsageError
from academia.knowledge.load import (
    AREAS,
    OBJECTS,
    PARTS,
    ROLES,
    in_scope,
)
from academia.knowledge.resolve import (
    Config,
    conditions_hold,
    source_list,
)


def _origin(o: dict) -> str:
    return o["kind"] + (f" {o['name']}" if o["kind"] != o["name"] else "")


def criteria_markdown(
    cfg: Config, applies: str | None = None, angles: list[str] | None = None
) -> str:
    """Review criteria (form ``criterion``) as Markdown, filtered by who applies them and by angle."""
    rows = [
        c
        for c in cfg.criteria.values()
        if conditions_hold(cfg, c)
        and (not applies or c["applies"] in (applies, "both"))
        and (not angles or c["angle"] in angles)
    ]
    out = ["# Review criteria", "", f"Sources: {source_list(cfg)}"]
    for angle in dict.fromkeys(c["angle"] for c in rows):
        out += ["", f"## {angle}", ""]
        out += [
            f"- **{c['id']}** ({_origin(c['origin'])}; {c['content']}; {c['scope']}; {c['applies']}) {c['question']}"
            for c in rows
            if c["angle"] == angle
        ]
    return "\n".join(out)


#: Objects whose items an agent needs while working on each scope of the context index.
_TEXT = ["prose", "data", "equation", "reference"]
SCOPE_OBJECTS = {
    **{p: _TEXT for p in [*PARTS, *ROLES]},
    "caption": ["caption", "data"],
    "table": ["table", "data"],
    "data-plot": ["figure", "caption", "data"],
    "schematic": ["figure", "caption"],
    "multi-panel": ["figure", "caption", "data"],
    "review-comment": ["prose"],
    "manuscript": OBJECTS,
}
#: Scopes ``resolve --scope`` accepts for the context index; ``manuscript`` is the whole paper
#: (a peer reviewer reads all of it through one angle).
INDEX_SCOPES = list(SCOPE_OBJECTS)
#: Scopes that take only the items naming them: ``all`` means running text, which a title,
#: the keywords and a referee report are not. Roles (summary, objectives, plan, ...) are running
#: text, so common principles reach them through ``all``.
_EXPLICIT = ["title", "keywords", "review-comment"]


def _first_sentence(text: str) -> str:
    m = re.match(r"(.+?[.?!])(?=\s+[A-Z\"(]|$)", text.strip())
    return m.group(1) if m else text.strip()


def _in_index(cfg: Config, item: dict, scope: str) -> bool:
    if item.get("content") not in SCOPE_OBJECTS[scope] or not conditions_hold(cfg, item):
        return False
    tokens = item.get("scope", "").split(",")
    if scope in _EXPLICIT:
        return scope in tokens
    if scope == "manuscript":
        return "review-comment" not in tokens
    if "review-comment" in tokens:
        return False
    return in_scope(item, scope)


def _dimensions_of(cfg: Config, item: dict) -> list[dict]:
    """Dimensions an item follows: the one with its id, or each named in its statement."""
    text = f"{item['id']} {item.get('scope', '')} {item.get('statement', '')} {item.get('question', '')}"
    return [
        d
        for d in cfg.dimensions.values()
        if d["id"] == item["id"]
        or re.search(r"(?<![\w.-])" + re.escape(d["id"]) + r"(?![\w-])", text)
    ]


def context_index(
    cfg: Config,
    task: str,
    scope: str,
    applies: str | None = None,
    angles: list[str] | None = None,
) -> list[str]:
    """What an agent must judge for ``task`` on ``scope``: one line per item.

    ``write``: the rules checked by a reviewer or a human (lint rules surface only as lint hits).
    ``review``: the criteria ``applies`` (``self`` by default) of ``angles`` (one review
    agent reads one angle; all angles when None); then ``= id = value`` for
    the dimension values of the scope's objects. Details: ``explain <id>``.
    """
    if scope not in SCOPE_OBJECTS:
        raise UsageError(
            f"unknown scope {scope!r}", remedy=f"pass --scope as one of {', '.join(INDEX_SCOPES)}"
        )
    if task not in ("write", "review"):
        raise UsageError(f"unknown task {task!r}", remedy="pass --task write or --task review")
    if task == "write" and scope == "manuscript":
        raise UsageError(
            "write works on one part at a time; manuscript scope is for review, one angle at a time",
            remedy="give the part being edited as --scope",
        )
    out = [
        f"{r['id']} — {_first_sentence(r['statement'])}"
        for r in cfg.rules.values()
        if task == "write" and not r["check"].startswith("lint:") and _in_index(cfg, r, scope)
    ]
    if task == "review":
        who = applies or "self"
        out += [
            f"{c['id']} — {_first_sentence(c['question'])}"
            for c in cfg.criteria.values()
            if c["applies"] in (who, "both")
            and (not angles or c["angle"] in angles)
            and _in_index(cfg, c, scope)
        ]
    objects = SCOPE_OBJECTS[scope]
    out += [
        f"= {d['id']} = {d['value']}" + (" (default)" if d["default_used"] else "")
        for d in cfg.dimensions.values()
        if d.get("content") in objects and d["value"] not in ("", "none")
    ]
    return out


def explain(cfg: Config, item_id: str) -> str:
    """Every field of the rule, criterion or dimension ``item_id``, with the dimension values it follows."""
    out: list[str] = []
    for kind, table in (("rule", cfg.rules), ("criterion", cfg.criteria)):
        it = table.get(item_id)
        if not it:
            continue
        out.append(f"{kind} {item_id} ({_origin(it['origin'])})")
        fields = (
            ["content", "kind", "scope", "check", "statement", "why", "good", "bad", "provenance"]
            if kind == "rule"
            else ["content", "scope", "angle", "applies", "question", "why", "provenance"]
        )
        out += [f"  {f}: {it[f]}" for f in fields if it.get(f)]
        out += [
            f"  dimension {d['id']} = {d['value']}"
            + (" (default)" if d["default_used"] else f" ({d['source']})")
            for d in _dimensions_of(cfg, it)
        ]
    d = cfg.dimensions.get(item_id)
    if d:
        out.append(f"dimension {item_id}")
        out += [f"  {f}: {d[f]}" for f in ("content", "options", "owner", "why") if d.get(f)]
        src = "default used" if d["default_used"] else d["source"]
        out.append(f"  value: {d['value']} ({src}; {d.get('evidence', '')})")
    if not out:
        raise KeyError(f"no rule, criterion or dimension {item_id}")
    return "\n".join(out)


def to_markdown(cfg: Config, scope: str | None = None) -> str:
    """Rules, dimensions, criteria and templates; ``scope`` keeps only rules and criteria naming that scope."""
    out = [
        "# Effective writing configuration",
        "",
        f"Project: {cfg.project or '(none: common only)'}",
        f"Sources: {source_list(cfg)}" + (f"; scope: {scope}" if scope else ""),
        "",
    ]
    out += ["## Dimensions", "", "| id | value | source | evidence |", "|---|---|---|---|"]
    for d in cfg.dimensions.values():
        src = "default used" if d["default_used"] else d["source"]
        out.append(f"| {d['id']} | {d['value']} | {src} | {d['evidence'].replace('|', '/')} |")
    for c in AREAS:
        rs = [
            r
            for r in cfg.rules.values()
            if r.get("content") == c and in_scope(r, scope) and conditions_hold(cfg, r)
        ]
        if not rs:
            continue
        out += ["", f"## Rules: {c}", ""]
        for r in rs:
            bad = f" Bad: {r['bad']}." if r.get("bad") else ""
            good = f" Good: {r['good']}." if r.get("good") else ""
            out.append(
                f"- **{r['id']}** ({_origin(r['origin'])}; {r['kind']}; {r['scope']}; {r['check']}) {r['statement']}{bad}{good}"
            )
    if scope is None and cfg.criteria:
        out += [
            "",
            criteria_markdown(cfg)
            .replace("# Review criteria", "## Review criteria", 1)
            .replace("\n## ", "\n### "),
        ]
    out += [
        "",
        "## Templates",
        "",
        *[f"- {t['path']} ({t['kind']} {t['name']})" for t in cfg.templates],
    ]
    proj = [v for v in cfg.vocabulary if v["origin"]["kind"] == "project"]
    if proj:
        out += ["", "## Project vocabulary", ""]
        for v in proj:
            rep = f" -> {v['replace']}" if v["replace"] else ""
            when = f"; when {v['when']}" if v["when"] else ""
            out.append(f"- {v['term']} ({v['class']}{rep}{when}) {v['why']}")
    return "\n".join(out)
