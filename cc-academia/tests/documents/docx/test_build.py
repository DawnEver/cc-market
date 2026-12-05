"""academia docx build: content is data (TOML), validated, never executed."""

from __future__ import annotations

import sys

import pytest

from academia.core.errors import UsageError
from conftest import extra

pytest.importorskip(**extra("docx"))

from docx import Document

from academia.documents.docx import build

CONTENT = """
title = "Plan"
kept_headings = ["Personnel"]

[[items]]
kind = "l1"
text = "Personnel"

[[items]]
kind = "l2"
text = "Work package one delivers the prototype"

[[items]]
kind = "p"
text = "A paragraph."

[[items]]
kind = "table"
rows = [["A", "B"], ["1", "2"]]
"""


def _write(tmp_path, text):
    path = tmp_path / "content.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_load_content_reads_toml_without_executing(tmp_path):
    before = set(sys.modules)
    content = build.load_content(_write(tmp_path, CONTENT))
    assert set(sys.modules) - before <= {"tomllib"}
    assert content.title == "Plan"
    assert content.kept_headings == ("Personnel",)
    assert [i.kind for i in content.items] == ["l1", "l2", "p", "table"]
    assert content.items[3].rows == (("A", "B"), ("1", "2"))


@pytest.mark.parametrize(
    ("snippet", "message"),
    [
        ('[[items]]\nkind = "l2p"\ntext = "x"\n', "unknown kind"),
        ('[[items]]\nkind = "l1"\n', "has no text"),
        ('[[items]]\nkind = "table"\nrows = []\n', "has no rows"),
        ('[[items]]\nkind = "p"\ntext = "x"\nchg = "kept"\n', "unknown key"),
    ],
)
def test_load_content_rejects_bad_items(tmp_path, snippet, message):
    with pytest.raises(UsageError, match=message):
        build.load_content(_write(tmp_path, 'title = "T"\n' + snippet))


def test_load_content_requires_title(tmp_path):
    with pytest.raises(UsageError, match="title"):
        build.load_content(_write(tmp_path, '[[items]]\nkind = "p"\ntext = "x"\n'))


def test_clean_and_review(tmp_path):
    content = build.load_content(_write(tmp_path, CONTENT))
    clean = build.build_clean(content)
    texts = [p.text for p in clean.paragraphs]
    assert texts[0] == "Plan" and "A paragraph." in texts
    baseline = tmp_path / "base.docx"
    clean.save(baseline)
    review = build.build_review(content, baseline, kept_above=0.82, edited_above=0.45)
    log = review.tables[0]
    assert len(log.rows) == 1  # everything kept: header row only


def test_thresholds_are_parameters(tmp_path):
    content = build.load_content(_write(tmp_path, CONTENT))
    baseline = tmp_path / "base.docx"
    doc = Document()
    doc.add_paragraph("Work package one delivers a prototype board")
    doc.save(baseline)
    item = content.items[1]
    texts = build.load_baseline_texts(baseline)
    assert build.classify_vs_baseline(item, texts, (), 0.99, 0.5) == "edited"
    assert build.classify_vs_baseline(item, texts, (), 0.5, 0.4) == "kept"
    assert build.classify_vs_baseline(item, texts, (), 0.999, 0.99) == "new"
    assert build.classify_vs_baseline(content.items[0], [], ("Personnel",), 0.82, 0.45) == "kept"
