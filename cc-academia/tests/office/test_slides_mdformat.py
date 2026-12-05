"""slides.mdformat: the one grammar of the slides transcript, written and read back by the same module."""

from academia.documents.slides import mdformat


def test_render_then_parse_is_the_identity_on_text_tables_and_notes():
    slides = [
        (
            1,
            "Title Slide",
            [
                (
                    (256, 2),
                    "## Slide looks like a heading\n<!-- like an anchor\n\\ leading backslash",
                ),
                ((256, 3), [["a|b", "c"], ["two\nlines", ""]]),
                ((256, "notes"), "speaker notes"),
            ],
        ),
        (2, "Blank", []),
    ]
    md = mdformat.render("deck.pptx", slides)
    blocks, stray = mdformat.parse(md)
    assert stray == []
    assert blocks == [
        (256, 2, "## Slide looks like a heading\n<!-- like an anchor\n\\ leading backslash"),
        (256, 3, mdformat.table_md([["a|b", "c"], ["two\nlines", ""]])),
        (256, "notes", "speaker notes"),
    ]
    assert mdformat.parse_table(blocks[1][2]) == [["a|b", "c"], ["two\nlines", ""]]


def test_text_outside_an_anchor_is_stray():
    _, stray = mdformat.parse("<!-- academia-slides source: d.pptx -->\n\nloose words\n")
    assert stray == ["loose words"]
