"""Loading helpers: vocabulary term matching and the scope filter."""

from __future__ import annotations

from academia.knowledge.load import (
    compile_term,
    in_scope,
    sub_term,
)


def test_compile_term_literal_phrases_word_bounded_and_regex_keeps_flags():
    assert compile_term("heavy duty").search("Heavy duty use")
    assert not compile_term("duty").search("heavy-duty")
    assert compile_term("/^How\\b/").search("How it works")
    assert not compile_term("/^How\\b/").search("how it works")


def test_scope_filter_keeps_all_and_named_parts_and_honours_exclusion():
    s = in_scope
    assert s({"scope": "all"}, "abstract") and s({"scope": "abstract,conclusion"}, "abstract")
    assert not s({"scope": "introduction"}, "abstract")
    assert not s({"scope": "!abstract"}, "abstract") and s({"scope": "!abstract"}, "body")


def test_sub_term_expands_group_references_and_keeps_other_backslashes():

    assert sub_term(r"(\d+)\s*rpm", r"\g<1>\,r/min", "at 3000 rpm") == r"at 3000\,r/min"
    assert sub_term(r"^(\w+)iz(e)$", r"\g<1>is\g<2>", "organize") == "organise"
