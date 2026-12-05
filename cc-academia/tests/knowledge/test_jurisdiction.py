"""Jurisdiction: an item in a source that does not own it, bad scopes and conditions are errors."""

from __future__ import annotations

import re

from academia.knowledge.explain import context_index, criteria_markdown
from academia.knowledge.load import (
    AREAS,
    OBJECTS,
)
from academia.knowledge.resolve import resolve
from knowledge_tree import (
    DIM_HEAD,
    RULE_HEAD,
    VAL_HEAD,
    VOC_HEAD,
    errors_for,
    rule,
    tsv,
)


def test_jurisdiction_value_in_a_source_that_does_not_own_it_names_its_owner():
    e = errors_for({"fields/f1/prose/values.tsv": tsv([VAL_HEAD, ["tone", "plain", "x"]])})
    assert re.search(r"tone is owned by preset, not field; set it in the preset source", e)


def test_jurisdiction_correctness_rule_outside_common_is_rejected():
    e = errors_for(
        {"fields/f1/prose/rules.tsv": tsv([RULE_HEAD, rule("grammar.z", "prose", "field")])}
    )
    assert (
        "grammar.z is a correctness rule; it belongs in knowledge/common/prose/rules.tsv and no source can relax it"
        in e
    )


def test_jurisdiction_no_source_redefines_a_common_rule():
    e = errors_for(
        {"fields/f1/prose/rules.tsv": tsv([RULE_HEAD, rule("style.y", "prose", "field")])}
    )
    assert (
        "rule style.y is already defined at common/prose/rules.tsv:3 (common); sources never override or relax"
        in e
    )


def test_jurisdiction_venue_holds_must_rules_only():
    e = errors_for(
        {
            "venues/v1/prose/rules.tsv": tsv(
                [RULE_HEAD, rule("v1.style", "prose", "venue", "principle")]
            )
        }
    )
    assert 'venue rule v1.style is "principle"; a venue holds format requirements (must) only' in e


def test_jurisdiction_source_column_content_folder_unknown_dimension_bad_option_no_evidence():
    e = errors_for(
        {
            "fields/f1/figure/rules.tsv": tsv([RULE_HEAD, rule("me.a", "prose", "common")]),
            "presets/me/table/values.tsv": tsv([VAL_HEAD, ["nosuch", "x", "y"]]),
            "venues/v1/reference/values.tsv": tsv([VAL_HEAD]),
        },
        [["preset", "me"], ["venue", "v1"], ["field", "f1"]],
    )
    assert 'rule me.a says source "common" but sits in a field source' in e
    assert 'rule me.a has content "prose"; it belongs in knowledge/fields/f1/prose/rules.tsv' in e
    assert 'no dimension "nosuch" is defined' in e
    assert 'tone="loud" is not one of the options "plain,ornate"' in errors_for(
        {"presets/me/prose/values.tsv": tsv([VAL_HEAD, ["tone", "loud", "r"]])}
    )
    assert "tone has no evidence" in errors_for(
        {"presets/me/prose/values.tsv": tsv([VAL_HEAD, ["tone", "plain", ""]])}
    )


def test_jurisdiction_two_sources_of_one_kind_disagreeing_is_an_error():
    e = errors_for(
        {"venues/v2/prose/values.tsv": tsv([VAL_HEAD, ["limit", "6", "other venue"]])},
        [["venue", "v1"], ["venue", "v2"]],
    )
    assert 'limit="6" conflicts with "5" from venue v1' in e


def test_jurisdiction_spelling_outside_common_definitions_outside_common_unknown_source():
    e = errors_for(
        {
            "fields/f1/prose/vocabulary/x.tsv": tsv(
                [VOC_HEAD, ["color", "spelling", "colour", "pair", "mech", "field", "all"]]
            ),
            "fields/f1/prose/dimensions.tsv": tsv(
                [DIM_HEAD, ["z", "prose", "a,b", "a", "preset", "w"]]
            ),
        },
        [["preset", "me"], ["field", "f1"], ["field", "nope"]],
    )
    assert (
        "spelling pairs are language correctness; they belong in knowledge/common/prose/vocabulary/spelling.tsv"
        in e
    )
    assert "dimension definitions live in knowledge/common/prose/dimensions.tsv" in e
    assert (
        'no field source "nope" in knowledge/fields/ (have: f1, f2); create it with the field-reading workflow'
        in e
    )


def test_jurisdiction_project_dimension_needs_project_ownership_and_project_rules_cannot_override():
    e = errors_for(
        {},
        [["preset", "me"], ["dimension", "tone", "plain", "x"]],
        {".academia/rules.tsv": tsv([RULE_HEAD, rule("style.y", "prose", "project")])},
    )
    assert "tone is owned by preset, not project" in e
    assert re.search(
        r"rule style\.y is already defined .*a project never overrides another source", e
    )


def test_scope_tokens_are_validated_and_policy_is_an_area_not_an_object():
    bad = dict(zip(RULE_HEAD, rule("me.s", "prose", "field"), strict=True))
    bad["scope"] = "results"
    e = errors_for({"fields/f1/prose/rules.tsv": tsv([RULE_HEAD, [bad[h] for h in RULE_HEAD]])})
    assert 'rule me.s scope "results" is not a scope' in e
    assert "editorial" not in OBJECTS and "policy" in AREAS
    assert '"editorial" is not an object type or area' in errors_for(
        {"common/editorial/rules.tsv": tsv([RULE_HEAD])}
    )


def test_scope_condition_gates_an_item_on_a_dimension_value(project_dir):
    """emd.contributions-not-abstract-copy applies only when introduction.contribution-list is not none."""
    crit = "emd.contributions-not-abstract-copy"
    cfg = resolve(project_dir([["field", "electrical-machine-design"]]))
    assert "introduction.contribution-list!=none" in cfg.criteria[crit]["scope"]
    ids = [x.split(" ")[0] for x in context_index(cfg, "review", "introduction")]
    assert crit in ids
    cfg.dimensions["introduction.contribution-list"]["value"] = "none"
    ids = [x.split(" ")[0] for x in context_index(cfg, "review", "introduction")]
    assert crit not in ids
    assert crit not in criteria_markdown(cfg)
    head = [*RULE_HEAD]
    row = dict(zip(head, rule("f1.c", "prose", "field"), strict=True))
    row["scope"] = "introduction,tone!=loud"
    e = errors_for({"fields/f1/prose/rules.tsv": tsv([head, [row[h] for h in head]])})
    assert 'rule f1.c condition "tone!=loud": loud is not an option of tone' in e
    row["scope"] = "introduction,nodim=a"
    e = errors_for({"fields/f1/prose/rules.tsv": tsv([head, [row[h] for h in head]])})
    assert 'rule f1.c condition "nodim=a": no dimension nodim' in e
