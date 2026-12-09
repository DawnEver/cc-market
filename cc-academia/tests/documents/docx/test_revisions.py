"""Review-mode render: every change is a Word revision the author can accept or reject.

A changed block keeps its old text as a deletion (w:del / w:delText) beside the new text as an insertion
(w:ins); both carry the author and the render time; revision ids are unique in the document.
"""

from __future__ import annotations

import datetime

import pytest

from conftest import extra

pytest.importorskip(**extra("docx"))

from docx import Document
from docx.oxml.ns import qn

from academia.cli import docx as docx_cli
from academia.cli import main
from academia.documents.docx import extract, render
from academia.documents.docx.revisions import Revision

WHEN = datetime.datetime(2026, 12, 4, 9, 30, tzinfo=datetime.UTC)
REV = Revision(author="Ada Author", when=WHEN)
BLOCK = Revision(author="Ada Author", when=WHEN, granularity="block")


def _template(tmp_path, build):
    path = tmp_path / "Paper.docx"
    doc = Document()
    build(doc)
    doc.save(path)
    md = tmp_path / "paper.md"
    md.write_text(extract.anchor_and_transcribe(str(path)), encoding="utf-8")
    return path, md


def _render(tmp_path, path, md, edit, revision=REV):
    md.write_text(edit(md.read_text(encoding="utf-8")), encoding="utf-8")
    out = tmp_path / "out" / "Paper-rev.docx"
    render.render(str(md), str(path), str(out), revision=revision)
    return out, Document(out).element.body


def _texts(elms, tag):
    return ["".join(t.text or "" for t in e.iter(qn(tag))) for e in elms]


def test_changed_paragraph_keeps_old_text_as_deletion_and_new_as_insertion(tmp_path):
    path, md = _template(tmp_path, lambda d: d.add_paragraph("The old claim stands."))
    out, body = _render(tmp_path, path, md, lambda t: t.replace("old claim", "new claim"), BLOCK)

    dels = body.findall(".//" + qn("w:del"))
    ins = body.findall(".//" + qn("w:ins"))
    assert "".join(_texts(dels, "w:delText")) == "The old claim stands."
    assert "".join(_texts(ins, "w:t")) == "The new claim stands."
    assert not [t for d in dels for t in d.iter(qn("w:t"))], "deleted runs hold w:delText only"
    for rev in dels + ins:
        assert rev.get(qn("w:author")) == "Ada Author"
        assert rev.get(qn("w:date")) == "2026-12-04T09:30:00Z"
    assert "The new claim stands." in extract.anchor_and_transcribe(str(out)), (
        "extract reads the accepted view"
    )


def _highlighted(doc, text):
    p = doc.add_paragraph()
    p.add_run(text).font.highlight_color = 7  # WD_COLOR_INDEX.YELLOW


def test_word_revision_drops_a_highlight_the_markdown_removed(tmp_path):
    path, md = _template(tmp_path, lambda d: _highlighted(d, "Fill in the department name."))
    _, body = _render(
        tmp_path, path, md, lambda t: t.replace("==Fill in the department name.==", "Fill in the group.")
    )

    kept = [
        r
        for r in body.iter(qn("w:r"))
        if r.getparent().tag != qn("w:del") and r.find(qn("w:t")) is not None
    ]
    assert "".join(_texts(kept, "w:t")) == "Fill in the group."
    assert not [r for r in kept if r.find(qn("w:rPr") + "/" + qn("w:highlight")) is not None]


def test_word_revision_drops_a_highlight_inside_a_word(tmp_path):
    def build(doc):
        p = doc.add_paragraph()
        p.add_run("Faster commercialisatio")
        p.add_run("n").font.highlight_color = 7  # WD_COLOR_INDEX.YELLOW
        p.add_run(" follows.")

    path, md = _template(tmp_path, build)
    _, body = _render(tmp_path, path, md, lambda t: t.replace("==n==", "n"))

    kept = [
        r
        for r in body.iter(qn("w:r"))
        if r.getparent().tag != qn("w:del") and r.find(qn("w:t")) is not None
    ]
    assert "".join(_texts(kept, "w:t")) == "Faster commercialisation follows."
    assert not [r for r in kept if r.find(qn("w:rPr") + "/" + qn("w:highlight")) is not None]


def test_word_revision_inserts_a_link_whole(tmp_path):
    path, md = _template(tmp_path, lambda d: d.add_paragraph("See the old site."))
    _, body = _render(
        tmp_path, path, md, lambda t: t.replace("old site", "[new site](https://example.org/)")
    )

    links = body.findall(".//" + qn("w:hyperlink"))
    assert _texts(links, "w:t") == ["new site"]


def test_block_revision_inserts_a_link_as_a_hyperlink(tmp_path):
    path, md = _template(tmp_path, lambda d: d.add_paragraph("See the old site."))
    out, body = _render(
        tmp_path,
        path,
        md,
        lambda t: t.replace("old site", "[new site](https://example.org/)"),
        BLOCK,
    )

    links = body.findall(".//" + qn("w:hyperlink"))
    assert _texts(links, "w:t") == ["new site"]
    rel = Document(out).part.rels[links[0].get(qn("r:id"))]
    assert rel.target_ref == "https://example.org/"


def test_revision_ids_are_unique_across_the_document(tmp_path):
    def build(d):
        d.add_paragraph("First paragraph.")
        d.add_paragraph("Second paragraph.")

    path, md = _template(tmp_path, build)
    _, body = _render(tmp_path, path, md, lambda t: t.replace("paragraph", "part"))
    ids = [e.get(qn("w:id")) for tag in ("w:ins", "w:del") for e in body.iter(qn(tag))]
    assert len(ids) == len(set(ids)) >= 4


def test_unchanged_paragraph_carries_no_revision(tmp_path):
    path, md = _template(tmp_path, lambda d: d.add_paragraph("Keep me."))
    _, body = _render(tmp_path, path, md, lambda t: t)
    assert body.find(".//" + qn("w:ins")) is None and body.find(".//" + qn("w:del")) is None


def test_inserted_paragraph_marks_its_paragraph_mark_inserted(tmp_path):
    path, md = _template(tmp_path, lambda d: d.add_paragraph("Anchor."))
    _, body = _render(tmp_path, path, md, lambda t: t + "\nA brand new paragraph.\n")
    new = [p for p in body.iter(qn("w:p")) if "brand new" in "".join(_texts([p], "w:t"))]
    assert new and new[0].find(f"{qn('w:pPr')}/{qn('w:rPr')}/{qn('w:ins')}") is not None


def test_merged_cell_paragraphs_are_deleted_not_dropped(tmp_path):
    def build(d):
        cell = d.add_table(rows=1, cols=1).cell(0, 0)
        cell.paragraphs[0].text = "Line one"
        cell.add_paragraph("line two")

    path, md = _template(tmp_path, build)
    _, body = _render(
        tmp_path, path, md, lambda t: t.replace("Line one line two", "One line"), BLOCK
    )
    assert "".join(_texts(body.findall(".//" + qn("w:del")), "w:delText")) == "Line oneline two"
    paras = body.findall(f".//{qn('w:tc')}/{qn('w:p')}")
    assert len(paras) == 2, "paragraphs stay until the deletion is accepted"
    assert paras[0].find(f"{qn('w:pPr')}/{qn('w:rPr')}/{qn('w:del')}") is not None


def test_table_rows_added_and_removed_are_row_revisions(tmp_path):
    def build(d):
        t = d.add_table(rows=3, cols=2)
        for r, (a, b) in enumerate([("H1", "H2"), ("a", "1"), ("b", "2")]):
            t.cell(r, 0).text, t.cell(r, 1).text = a, b

    path, md = _template(tmp_path, build)
    _, body = _render(tmp_path, path, md, lambda t: t.replace("| b | 2 |", "| c | 3 |\n| d | 4 |"))
    rows = body.findall(f".//{qn('w:tr')}")
    assert len(rows) == 4
    added = rows[3]
    assert added.find(f"{qn('w:trPr')}/{qn('w:ins')}") is not None
    assert added.find(".//" + qn("w:del")) is None, "a new row has nothing to delete"

    _, body = _render(tmp_path, path, md, lambda t: t.replace("| c | 3 |\n| d | 4 |\n", ""))
    rows = body.findall(f".//{qn('w:tr')}")
    assert len(rows) == 3 and rows[2].find(f"{qn('w:trPr')}/{qn('w:del')}") is not None


def test_clean_render_has_no_revisions(tmp_path):
    path, md = _template(tmp_path, lambda d: d.add_paragraph("Old."))
    _, body = _render(tmp_path, path, md, lambda t: t.replace("Old", "New"), revision=None)
    assert body.find(".//" + qn("w:ins")) is None and body.find(".//" + qn("w:del")) is None


def test_revision_now_is_utc():
    rev = Revision.now("X")
    assert rev.when.tzinfo is not None and rev.when.utcoffset() == datetime.timedelta(0)


def test_cli_author_option_and_git_default(tmp_path, monkeypatch):
    path, md = _template(tmp_path, lambda d: d.add_paragraph("Old."))
    md.write_text(md.read_text(encoding="utf-8").replace("Old", "New"), encoding="utf-8")
    out = tmp_path / "a.docx"
    assert main(["docx", "render", str(md), str(path), str(out), "--author", "Given Name"]) == 0
    authors = {e.get(qn("w:author")) for e in Document(out).element.body.iter(qn("w:ins"))}
    assert authors == {"Given Name"}

    monkeypatch.setattr(docx_cli, "git_user_name", lambda: "Git User")
    out = tmp_path / "b.docx"
    assert main(["docx", "render", str(md), str(path), str(out)]) == 0
    authors = {e.get(qn("w:author")) for e in Document(out).element.body.iter(qn("w:ins"))}
    assert authors == {"Git User"}

    monkeypatch.setattr(docx_cli, "git_user_name", lambda: "")
    assert main(["docx", "render", str(md), str(path), str(tmp_path / "c.docx")]) == 2
