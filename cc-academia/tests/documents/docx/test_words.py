"""``academia docx words``: the visible word count of a working-copy Markdown, against a limit."""

from __future__ import annotations

from academia.cli.dispatch import main
from academia.core.errors import EXIT_USAGE
from academia.documents.docx import words

MD = """<!-- academia docx extract transcript of: a.docx -->
<!-- anchors: ccxN | do not delete anchor comments -->

# <!-- ccx1 --> Project title here

<!-- ccx2 --> **Bold** text with ==highlight== and a [link label](https://example.org/a-b-c).

- <!-- ccx3 --> One item

| A | B |
|---|---|
| cell one | two |

<!-- ccx4 -->
"""


def test_counts_only_what_a_reader_sees():
    assert words.visible_text(MD).split() == [
        "Project",
        "title",
        "here",
        "Bold",
        "text",
        "with",
        "highlight",
        "and",
        "a",
        "link",
        "label.",
        "One",
        "item",
        "A",
        "B",
        "cell",
        "one",
        "two",
    ]
    assert words.count(MD) == 18


def test_cli_passes_under_the_limit_and_refuses_over_it(tmp_path, capsys):
    md = tmp_path / "advert.md"
    md.write_text(MD, encoding="utf-8")
    assert main(["docx", "words", str(md), "--limit", "18"]) == 0
    assert "18 words" in capsys.readouterr().out
    assert main(["docx", "words", str(md), "--limit", "10"]) == EXIT_USAGE
    err = capsys.readouterr().err.splitlines()
    assert err[0].startswith("error: 18 words, over the limit of 10")
    assert err[1].startswith("fix: cut 8 word(s)")
