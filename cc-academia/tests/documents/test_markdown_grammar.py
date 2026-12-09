"""documents.markdown: the one Markdown grammar the lint and the docx transcript share."""

import pytest

from academia.documents import markdown as md


@pytest.mark.parametrize(
    ("src", "spans"),
    [
        ("plain", [("plain", "")]),
        (
            "a **b** *c* `d` e",
            [("a ", ""), ("b", "b"), (" ", ""), ("c", "i"), (" ", ""), ("d", "code"), (" e", "")],
        ),
        ("see [docs](https://x.org/a b)", [("see ", ""), ("docs", ("link", "https://x.org/a b"))]),
        ("==**x**== and ==y z==", [("x", "hl+b"), (" and ", ""), ("y z", "hl")]),
        ("cost \\$5, a\\*b, \\_x\\_", [("cost $5, a*b, _x_", "")]),
        (
            "k $x^2$ and $$E=mc^2$$",
            [("k ", ""), ("x^2", "math"), (" and ", ""), ("E=mc^2", "display")],
        ),
        ("snake_case_name stays", [("snake_case_name stays", "")]),
        ("__b__ _i_", [("b", "b"), (" ", ""), ("i", "i")]),
        ("![alt](p.png)", [("alt", ("image", "p.png"))]),
    ],
)
def test_inline_spans(src, spans):
    assert md.inline_spans(src) == spans


@pytest.mark.parametrize(
    "spans",
    [
        [("a*b | c\\d == e $5 _x_ [l](u) `q`", "")],
        [("bold", "b"), (" then ", ""), ("it", "i"), (" ", ""), ("x = 1", "code")],
        [
            ("mark", "hl"),
            (" ", ""),
            ("both", "hl+b"),
            (" ", ""),
            ("lbl", ("link", "https://e.org")),
        ],
        [("x^2", "math")],
    ],
)
def test_markup_then_parse_is_the_identity(spans):
    assert md.inline_spans(md.inline_markup(spans)) == spans


def test_table_cells_split_on_unescaped_pipes_only():
    assert md.table_cells("| a \\| b | c |") == ["a | b", "c"]
    assert md.TABLE_RULE.match("|---|:---:|")


def test_any_ascii_punctuation_escape_reads_literally():
    assert md.inline_spans(r"\#1 and \_x\_ and **a\*b**") == [("#1 and _x_ and ", ""), ("a*b", "b")]


def test_code_with_backtick_and_backslash_round_trips():
    spans = [("a`b\\c", "code"), (" ", ""), ("h`l", "hl+code")]
    assert md.inline_spans(md.inline_markup(spans)) == spans


def test_html_comments_are_not_text():
    src = "# <!-- ccx1 --> About\n\n<!-- ccx2 --> The loss is 3 W.\n\n<!-- ccx3 -->\n"
    units = md.md_units(src, {})
    assert [(u["section"], u["text"]) for u in units] == [("About", "The loss is 3 W.")]
