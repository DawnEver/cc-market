"""A Markdown manuscript (IEEE-style paper draft) through the format-agnostic parser and the write CLI:
citations, references, captions, footnotes, display maths, tables, project discovery from the file,
word count, and the checks the format cannot express reported as skipped. Text is synthetic."""

from __future__ import annotations

import json

from academia.check.prose import lint_source
from academia.check.prose_state import prepare
from academia.documents.source import parse
from academia.knowledge.resolve import resolve
from knowledge_tree import cleanup, profile, run_cli, tmp_tree

IEEE = resolve(None, extra={"venue": ["ieee"]})

PAPER = """# A Synthetic Title for Hairpin Windings

## Abstract
The paper studies hairpin windings for traction machines.

## Introduction
Previous studies set guidelines for hairpin windings [2]–[3], [5]–[9].
The slot number links the layout to the loss [4].
The footnote mark is here[^n].

![Fig. 1. Winding layout of the stator.](fig1.png)

$$
P = I^2 R
$$

where the resistance sets the loss of the winding.

| Quantity | Value |
| --- | --- |
| Slot number | 72 |

[^n]: A footnote body.

## REFERENCES
[1]\tA. Author, B. Author, and C. Author, "A Study of High Power Density Machines," IEEE Trans., 2024.
[2]\tD. Author, "Rotor/stator Interfaces," Available: https://example.com/a/b/c.
"""


def md(src):
    return lint_source(src, "paper.md", prepare(IEEE), {})


def test_parse_selects_the_format_by_extension():
    assert parse(PAPER, "paper.md").format == "markdown"
    assert parse("\\section{Introduction}\nText here.\n", "paper.tex").format == "latex"


def test_markdown_citation_groups_read_as_one_citation_token():
    p = parse(PAPER, "paper.md")
    u = next(u for u in p.units if u["raw"].startswith("Previous"))
    assert u["text"] == "Previous studies set guidelines for hairpin windings X."
    assert u["section"] == "Introduction"


def test_markdown_references_section_carries_no_prose():
    p = parse(PAPER, "paper.md")
    assert not [u for u in p.units if "Author" in u["raw"]]
    assert not [tl for tl in p.lines if "Author" in tl["s"]]
    hits = md(PAPER)
    assert not [h for h in hits if h["line"] >= 25], hits


def test_markdown_image_alt_text_is_a_caption_and_maths_is_a_display():
    p = parse(PAPER, "paper.md")
    assert [c["raw"] for c in p.captions] == ["Fig. 1. Winding layout of the stator."]
    assert p.captions[0]["section"] == "caption"
    assert not [u for u in p.units if "P = I" in u["raw"]]
    assert p.display_ends == [15]


def test_markdown_footnotes_tables_and_display_paragraph_are_checked():
    p = parse(PAPER, "paper.md")
    assert p.footnotes == [9]
    assert p.tables == [
        {"line": 19, "cells": ["Quantity", "Value"]},
        {"line": 21, "cells": ["Slot number", "72"]},
    ]
    rules = {h["rule"] for h in md(PAPER)}
    assert "ieee.no-footnotes" in rules
    assert "equation.paragraph-after-display" in rules


def test_latex_parse_keeps_its_own_marks():
    tex = "Text\\footnote{x} here.\n\\begin{equation}\na=b\n\\end{equation}\n\nwhere a is set.\n"
    p = parse(tex, "t.tex")
    assert p.footnotes == [1]
    assert p.display_ends == [4]
    assert p.skipped == {}


def test_markdown_declares_the_checks_it_cannot_express():
    assert "mech.unit-spacing" in parse(PAPER, "paper.md").skipped


def _project(files):
    return tmp_tree(
        {
            ".academia/profile.tsv": profile([["genre", "paper"], ["venue", "ieee"]]),
            **files,
        }
    )


def test_lint_prose_finds_the_project_from_the_file_and_reports_skips(capsys, monkeypatch):
    d = _project({"scratch/paper.md": PAPER})
    try:
        _, out, _ = run_cli(
            ["lint-prose", str(d / "scratch" / "paper.md")], d.parent, capsys, monkeypatch
        )
        assert "no .academia/profile.tsv found" not in out, out
        assert "skipped for Markdown: mech.unit-spacing" in out
        _, out, _ = run_cli(
            ["lint-prose", "--json", str(d / "scratch" / "paper.md")], d.parent, capsys, monkeypatch
        )
        data = json.loads(out)
        assert data["project"] == str(d.resolve())
        assert "mech.unit-spacing" in data["skipped"]["paper.md"]
    finally:
        cleanup(d)


def test_lint_without_files_names_both_formats(capsys, monkeypatch):
    d = _project({})
    try:
        code, _, err = run_cli(["lint-prose"], d, capsys, monkeypatch)
        assert code == 2
        assert ".tex" in err and ".md" in err
    finally:
        cleanup(d)


def test_lint_table_reads_markdown_tables(capsys, monkeypatch):
    d = _project({"paper.md": PAPER})
    try:
        _, out, err = run_cli(["lint-table", "paper.md"], d, capsys, monkeypatch)
        assert "table hits" in out, err
    finally:
        cleanup(d)


def test_word_count_on_markdown_counts_per_section_without_references(capsys, monkeypatch):
    d = _project({"paper.md": PAPER})
    try:
        code, out, err = run_cli(["word-count", "--json", "paper.md"], d, capsys, monkeypatch)
        assert code == 0, err
        data = json.loads(out)
        names = [s["name"] for s in data["sections"]]
        assert names == ["Abstract", "Introduction"]
        assert data["sections"][0]["sum"] == 8
        assert data["total"] == sum(s["sum"] for s in data["sections"])
    finally:
        cleanup(d)


def test_lint_tables_reads_markdown_pipe_tables():
    from academia.check.table import lint_tables

    tab = "| Stator OD [mm] | 180.0 |\n| --- | --- |\n| Slots / poles | 48 / 4 |\n"
    rules = [h["rule"] for h in lint_tables(tab, "t.md", IEEE)]
    assert rules == [
        "table.full-names",
        "table.one-quantity-per-cell",
        "table.one-quantity-per-cell",
    ]


def test_hand_typed_numbers_found_in_markdown_prose_only():
    from academia.check.numbers import hand_typed

    res = [{"id": "gain", "value": "0.5", "unit": "kW"}]
    src = "## Results\n\nThe skew adds 0.5 kW.\n\n## REFERENCES\n[1] A. Author, 0.5 kW drives, 2020.\n"
    assert [(h["line"], h["id"]) for h in hand_typed(src, res, "p.md")] == [(3, "gain")]


def test_hit_text_keeps_the_citation_as_written():
    hits = md(
        "## Introduction\nThe slot number links the layout to the loss [4], while the pitch sets it.\n"
    )
    assert any("[4]" in h["text"] for h in hits), hits


def test_list_separator_semicolon_is_not_a_semicolon_chain():
    src = (
        "## Introduction\nThe contributions are threefold:\n"
        "1) a classification of pins by span and shift;\n"
        "2) a feasibility assessment of connection patterns; and\n"
        "3) a design workflow for the slot number.\n"
    )
    assert not [h for h in md(src) if h["rule"] == "sentence.no-semicolon-chain"]
    assert [
        h
        for h in md("## Introduction\nThe pins bend; the ends weld.\n")
        if h["rule"] == "sentence.no-semicolon-chain"
    ]
