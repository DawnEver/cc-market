"""lint-prose source-format checks: footnotes, numbers, display paragraphs, abstract, abbreviations."""

from __future__ import annotations

from .prose_configs import COMMON, FULL, has, hits


def test_ieee_footnote_numbers_and_display_paragraph_are_lint():
    assert has("A fact\\footnote{aside} holds.\n", "ieee.no-footnotes", FULL)
    assert not has("A fact holds.\n", "ieee.no-footnotes", FULL)
    assert not has("{\\footnotesize A fact holds.}\n", "ieee.no-footnotes", FULL)
    assert has("The ratio is .25 here.\n", "ieee.numbers", FULL)
    assert has("The speed rises from 5-50 r/min.\n", "ieee.numbers", FULL)
    assert not has("The ratio is 0.25 from 5 to 50 here.\n", "ieee.numbers", FULL)
    detached = "\\begin{equation}\nP = k B^2\n\\end{equation}\n\nwhere k is a constant.\n"
    attached = "\\begin{equation}\nP = k B^2\n\\end{equation}\nwhere k is a constant.\n"
    assert has(detached, "equation.paragraph-after-display", FULL)
    assert not has(attached, "equation.paragraph-after-display", FULL)
    h = next(x for x in hits(detached, FULL) if x["rule"] == "equation.paragraph-after-display")
    assert "blank line" in h["message"]


def test_ieee_abstract_format_paragraphs_and_word_range():
    one = "\\section*{Abstract}\nShort abstract sentence one.\nShort abstract sentence two.\n"
    two = (
        "\\section*{Abstract}\nFirst paragraph sentence here.\n\nSecond paragraph sentence here.\n"
    )
    rules = [x["message"] for x in hits(one, FULL) if x["rule"] == "ieee.abstract-format"]
    assert any("words" in m for m in rules)  # 8 words < 150
    assert any(
        "paragraph" in x["message"] for x in hits(two, FULL) if x["rule"] == "ieee.abstract-format"
    )
    assert not has(one, "ieee.abstract-format", COMMON)


def test_ieee_abbreviation_used_before_its_definition():
    src = (
        "\\section{Introduction}\nThe VSD splits the currents.\n"
        "Vector space decomposition (VSD) maps the phases.\nThe VSD planes are orthogonal.\n"
    )
    got = [x for x in hits(src, FULL) if x["rule"] == "ieee.abbreviations"]
    assert [x["line"] for x in got] == [2] and "VSD" in got[0]["message"]
