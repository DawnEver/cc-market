"""lint-prose on Markdown: role-aware units from headings, images and tables skipped, list items as units;
plus the false positives seen on a Markdown tutorial proposal. Sentences are synthetic."""

from __future__ import annotations

import copy

from academia.check.prose import lint_source
from academia.check.prose_state import prepare
from academia.documents.markdown import heading_role, md_units
from academia.knowledge.resolve import resolve

COMMON = resolve(None)
ROLES = {
    "summary": ["Tutorial Abstract"],
    "objectives": ["Tutorial Goal"],
    "plan": ["Tutorial Outline"],
    "bio": ["Bio of Presenters"],
}

DOC = """# Tutorial Proposal

## Tutorial Abstract (≤250 words)

The tutorial covers hairpin windings for traction machines.

## Tutorial Outline

- Session one covers the winding layout
  - The layout sets the slot fill factor.
  - The ends set the axial length.

![](figures/a/b.png)

| Part | Minutes |
| --- | --- |
| Intro/Setup | 10 |

#### Bio of Presenters

The first presenter leads the machines group.
"""


def md(src, cfg=COMMON, roles=ROLES):
    return lint_source(src, "p.md", prepare(cfg), roles)


def test_heading_role_matches_text_ignoring_trailing_parenthetical():
    assert heading_role("Tutorial Abstract (≤250 words)", ROLES) == "summary"
    assert heading_role("tutorial outline", ROLES) == "plan"
    assert heading_role("Something Else", ROLES) == ""


def test_md_units_carry_section_and_role_skip_images_and_tables_and_split_list_items():
    us = md_units(DOC, ROLES)
    by = {u["raw"]: u for u in us}
    assert by["The tutorial covers hairpin windings for traction machines."]["role"] == "summary"
    assert by["Session one covers the winding layout"]["role"] == "plan"
    assert by["The layout sets the slot fill factor."]["line"] == 10
    assert by["The ends set the axial length."]["role"] == "plan"
    assert by["The first presenter leads the machines group."]["role"] == "bio"
    assert not any("png" in u["raw"] or "|" in u["raw"] for u in us)
    assert not any(u["raw"].startswith("#") for u in us)


def test_md_images_and_table_rows_are_not_slash_lists():
    assert not [h for h in md(DOC) if h["rule"] == "mech.no-slash-list"]


def test_md_list_items_are_not_concatenated_into_one_long_sentence():
    items = "## Tutorial Outline\n\n" + "".join(
        f"- Item {i} covers the winding layout of the machine in the traction drive\n"
        for i in range(6)
    )
    assert not [h for h in md(items) if h["rule"] == "sentence.max-words"]


def test_vocabulary_scope_uses_the_role_token():
    cfg = copy.deepcopy(COMMON)
    base = next(v for v in cfg.vocabulary if v["class"] == "caution")
    cfg.vocabulary.append(
        {**base, "term": r"/\bwinding layout\b/i", "replace": "", "when": "", "scope": "plan"}
    )
    src = "## Tutorial Abstract\n\nThe winding layout matters here.\n\n## Tutorial Outline\n\n- The winding layout matters here.\n"
    lines = [h["line"] for h in md(src, cfg) if "winding layout" in h["message"]]
    assert lines == [7]


def test_compound_hyphen_not_when_the_compound_is_a_noun():
    def ch(s):
        return [h for h in md(s) if h["rule"] == "mech.compound-hyphen"]

    assert not ch("The state of the art now includes aluminium hairpin windings.\n")
    assert not ch("The high voltage stresses the insulation of the winding.\n")
    assert ch("The state of the art machines use hairpin windings in the stator.\n")
    assert ch("The high voltage insulation ages faster in the drive.\n")


def test_spelling_program_in_a_computer_sense_is_kept():
    cfg = copy.deepcopy(COMMON)
    cfg.dimensions["spelling.variant"] = {**cfg.dimensions["spelling.variant"]}
    st = prepare(cfg)
    from academia.check.prose_spelling import spelling

    def sp(s):
        return [h["word"] for h in spelling(s, "british", st)]

    assert sp("The CNC bending programs shape each hairpin.\n") == []
    assert sp("A computer program sets the bending angles.\n") == []
    assert sp("The research program funds three groups.\n") == ["program"]


def test_unit_thin_space_not_suggested_on_markdown():
    s = "The pump delivers 75 kW at the rated point of the drive.\n"
    assert not [h for h in md(s) if h["rule"] == "mech.unit-spacing"]
    assert [h for h in lint_source(s, "t.tex", prepare(COMMON)) if h["rule"] == "mech.unit-spacing"]


def rules_of(src, cfg=COMMON, roles=ROLES):
    return {h["rule"] for h in md(src, cfg, roles)}


def test_how_items_allowed_in_plan_but_flagged_elsewhere():
    rid = "sentence.no-noun-clause-subject"
    plan = "## Tutorial Outline\n\n- How the tool searches the complete design space for a given slot number.\n"
    summary = "## Tutorial Abstract\n\nHow the tool searches the design space is set by the slot number.\n"
    assert rid not in rules_of(plan)
    assert rid in rules_of(summary)


def test_compound_subject_not_when_and_joins_two_verbs():
    rid = "grammar.compound-subject-agreement"
    assert rid not in rules_of(
        "## Notes\n\nThe tool calculates and locates the highest voltage in the slots.\n"
    )
    assert rid not in rules_of(
        "## Notes\n\nHe became a lecturer in 2023 and was promoted to professor in 2025.\n"
    )
    assert rid in rules_of(
        "## Notes\n\nThe rotor and the stator is cooled by the same oil circuit.\n"
    )


def test_slash_of_known_units_is_not_a_list():
    rid = "mech.no-slash-list"
    assert rid not in rules_of(
        "## Notes\n\nThe demonstrator reaches a power density above 15 kW/kg at peak load.\n"
    )
    assert rid in rules_of(
        "## Notes\n\nThe rotor/stator interface carries most of the heat to the housing.\n"
    )


def _tutorial_cfg():
    from knowledge_tree import cleanup, profile, tmp_tree

    d = tmp_tree({".academia/profile.tsv": profile([["genre", "tutorial-proposal"]])})
    try:
        return resolve(d)
    finally:
        cleanup(d)


SCHEDULE = """## Tutorial Outline

(The tutorial has three parts with {total} minutes of teaching and two {brk}-min breaks.)

**Part 1: Background (50 min)** -- Instructor: A

- Roadmaps (20 min)
- Production line (25 min)
- Q&A (5 min)

**Break (10 min)**

**Part 2: Design (60 min)**

- Principles ({p2a} min)
- Hands-on (35 min)
- Q&A (5 min)

**Break (10 min)**

**Part 3: Validation (50 min)**

- Models (45 min)
- Q&A (5 min)
"""


def _schedule_hits(src):
    return [
        h["message"]
        for h in md(src, _tutorial_cfg())
        if h["rule"] == "tutorial-proposal.schedule-sums"
    ]


def test_schedule_consistent_has_no_hit():
    assert _schedule_hits(SCHEDULE.format(total=160, brk=10, p2a=20)) == []


def test_schedule_item_sum_differs_from_part():
    (m,) = _schedule_hits(SCHEDULE.format(total=160, brk=10, p2a=25))
    assert "Part 2" in m and "65" in m and "60" in m


def test_schedule_stated_teaching_and_breaks_must_match():
    ms = _schedule_hits(SCHEDULE.format(total=180, brk=15, p2a=20))
    assert any("160" in m and "180" in m for m in ms)
    assert any("15" in m and "10" in m and "break" in m for m in ms)


def test_schedule_not_checked_without_the_genre():
    assert not [
        h for h in md(SCHEDULE.format(total=180, brk=15, p2a=25)) if "schedule" in h["rule"]
    ]


def test_schedule_session_length_counts_breaks():
    cfg = _tutorial_cfg()
    cfg.dimensions["schedule.session-minutes"] = {
        **cfg.dimensions["schedule.session-minutes"],
        "value": "180",
    }
    ok = SCHEDULE.format(total=160, brk=10, p2a=20)
    assert not [h for h in md(ok, cfg) if h["rule"] == "tutorial-proposal.schedule-sums"]
    long = ok.replace("Break (10 min)", "Break (25 min)")
    assert any(
        "210" in h["message"]
        for h in md(long, cfg)
        if h["rule"] == "tutorial-proposal.schedule-sums"
    )
