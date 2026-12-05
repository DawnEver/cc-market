"""Word-level tracked changes: only the words that changed are revisions.

Accepting every revision yields the new text, rejecting every revision yields the old text, and the
template's run formatting (bold, superscript, fields) survives on unchanged and deleted words.
"""

from __future__ import annotations

import copy
import datetime

import pytest

pytest.importorskip("docx", reason="the docx extra is not installed")

from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn

from academia.cli import main
from academia.documents.docx import extract, render
from academia.documents.docx.revisions import Revision

WHEN = datetime.datetime(2026, 12, 4, 9, 30, tzinfo=datetime.UTC)


def _rev(granularity="word"):
    return Revision(author="Ada Author", when=WHEN, granularity=granularity)


def _accept(p):
    p = copy.deepcopy(p)
    for d in list(p.iter(qn("w:del"))):
        if d.getparent().tag != qn("w:rPr"):
            d.getparent().remove(d)
    for i in list(p.iter(qn("w:ins"))):
        if i.getparent().tag != qn("w:rPr"):
            i.getparent().replace(i, i[0]) if len(i) == 1 else _unwrap(i)
    return p


def _reject(p):
    p = copy.deepcopy(p)
    for i in list(p.iter(qn("w:ins"))):
        if i.getparent().tag != qn("w:rPr"):
            i.getparent().remove(i)
    for d in list(p.iter(qn("w:del"))):
        if d.getparent().tag != qn("w:rPr"):
            _unwrap(d)
    for t in list(p.iter(qn("w:delText"))):
        t.tag = qn("w:t")
    return p


def _unwrap(e):
    parent = e.getparent()
    for child in list(e):
        e.addprevious(child)
    parent.remove(e)


def _text(p):
    return "".join(t.text or "" for t in p.iter(qn("w:t")))


def _bold_text(p):
    return "".join(
        t.text or ""
        for r in p.iter(qn("w:r"))
        if r.find(f"{qn('w:rPr')}/{qn('w:b')}") is not None
        for t in r.iter(qn("w:t"), qn("w:delText"))
    )


def _round_trip(tmp_path, build, edit, revision):
    path = tmp_path / "Paper.docx"
    doc = Document()
    build(doc)
    doc.save(path)
    md = tmp_path / "paper.md"
    md.write_text(edit(extract.anchor_and_transcribe(str(path))), encoding="utf-8")
    out = tmp_path / "out.docx"
    render.render(str(md), str(path), str(out), revision=revision)
    old = Document(path).element.body.findall(qn("w:p"))
    new = Document(out).element.body.findall(qn("w:p"))
    return old, new


def _styled(d):
    p = d.add_paragraph("The ")
    p.add_run("bold").bold = True
    p.add_run(" claim, as shown").italic = False
    p.add_run("12").font.superscript = True
    p.add_run(", stands firm.")


def test_only_changed_words_become_revisions(tmp_path):
    _, new = _round_trip(
        tmp_path,
        lambda d: d.add_paragraph("The old claim stands firm."),
        lambda t: t.replace("old claim", "new claim"),
        _rev(),
    )
    (p,) = new
    dels = "".join(t.text for t in p.iter(qn("w:delText")))
    ins = "".join(t.text for i in p.iter(qn("w:ins")) for t in i.iter(qn("w:t")))
    assert (dels, ins) == ("old", "new")
    assert _text(_accept(p)) == "The new claim stands firm."
    assert _text(_reject(p)) == "The old claim stands firm."


def test_accept_and_reject_round_trip_keeps_formatting(tmp_path):
    def edit(t):
        return t.replace("claim, as shown", "result, as reported").replace("firm", "today")

    old, new = _round_trip(tmp_path, _styled, edit, _rev())
    (p,) = new
    assert _text(_accept(p)) == "The bold result, as reported12, stands today."
    rejected = _reject(p)
    assert _text(rejected) == _text(old[0]) == "The bold claim, as shown12, stands firm."
    assert _bold_text(rejected) == "bold"
    sup = [
        _text(r)
        for r in rejected.iter(qn("w:r"))
        if r.find(f"{qn('w:rPr')}/{qn('w:vertAlign')}") is not None
    ]
    assert sup == ["12"], "the superscript run is kept as it was"


def test_inserted_words_take_the_neighbouring_run_formatting(tmp_path):
    def build(d):
        d.add_paragraph().add_run("Big words here.").font.size = 200000

    _, new = _round_trip(tmp_path, build, lambda t: t.replace("words", "bold words"), _rev())
    (p,) = new
    (ins,) = [i for i in p.iter(qn("w:ins")) if i.getparent().tag == qn("w:p")]
    assert ins.find(f".//{qn('w:sz')}") is not None
    assert _text(_accept(p)) == "Big bold words here."


def test_field_is_kept_whole_when_its_text_is_unchanged(tmp_path):
    def build(d):
        p = d.add_paragraph("See ")
        for xml in (
            '<w:r %s><w:fldChar w:fldCharType="begin"/></w:r>',
            '<w:r %s><w:instrText xml:space="preserve"> ADDIN CITE </w:instrText></w:r>',
            '<w:r %s><w:fldChar w:fldCharType="separate"/></w:r>',
            "<w:r %s><w:t>[1]</w:t></w:r>",
            '<w:r %s><w:fldChar w:fldCharType="end"/></w:r>',
        ):
            p._p.append(parse_xml(xml % nsdecls("w")))
        p.add_run(" for details.")

    _, new = _round_trip(tmp_path, build, lambda t: t.replace("details", "proof"), _rev())
    (p,) = new
    assert p.find(f".//{qn('w:instrText')}") is not None, "the field code is untouched"
    assert p.find(f".//{qn('w:delInstrText')}") is None
    assert _text(_accept(p)) == "See [1] for proof."
    assert _text(_reject(p)) == "See [1] for details."


def test_block_granularity_rewrites_the_whole_paragraph(tmp_path):
    _, new = _round_trip(
        tmp_path,
        lambda d: d.add_paragraph("The old claim stands."),
        lambda t: t.replace("old", "new"),
        _rev("block"),
    )
    (p,) = new
    assert "".join(t.text for t in p.iter(qn("w:delText"))) == "The old claim stands."


def test_cli_granularity_option(tmp_path):
    path = tmp_path / "P.docx"
    doc = Document()
    doc.add_paragraph("Alpha beta gamma.")
    doc.save(path)
    md = tmp_path / "p.md"
    md.write_text(
        extract.anchor_and_transcribe(str(path)).replace("beta", "delta"), encoding="utf-8"
    )
    for granularity, deleted in (("word", "beta"), ("block", "Alpha beta gamma.")):
        out = tmp_path / f"{granularity}.docx"
        args = ["render", str(md), str(path), str(out), "--author", "A"]
        assert main(["docx", *args, "--revision-granularity", granularity]) == 0
        body = Document(out).element.body
        assert "".join(t.text for t in body.iter(qn("w:delText"))) == deleted


def _deleted_mark(p):
    return p.find(f"{qn('w:pPr')}/{qn('w:rPr')}/{qn('w:del')}") is not None


def test_new_paragraph_inherits_the_preceding_block_properties(tmp_path):
    def build(d):
        p = d.add_paragraph("[1] First reference.", style="List Number")
        p.paragraph_format.left_indent = 360000
        num = f'<w:numPr {nsdecls("w")}><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>'
        p._p.get_or_add_pPr().append(parse_xml(num))

    _, new = _round_trip(
        tmp_path, build, lambda t: t.rstrip() + "\n\n[2] Second reference.\n", _rev()
    )
    first, added = new
    for tag in ("w:pStyle", "w:numPr", "w:ind"):
        a, b = first.find(f"{qn('w:pPr')}/{qn(tag)}"), added.find(f"{qn('w:pPr')}/{qn(tag)}")
        assert b is not None and (a is None or a.attrib == b.attrib), tag
    assert added.find(f"{qn('w:pPr')}/{qn('w:rPr')}/{qn('w:ins')}") is not None


def test_emptied_paragraph_deletes_its_paragraph_mark(tmp_path):
    def build(d):
        d.add_paragraph("Keep this.")
        d.add_paragraph("Drop this.")

    _, new = _round_trip(tmp_path, build, lambda t: t.replace("Drop this.", ""), _rev())
    assert _deleted_mark(new[1]) and not _deleted_mark(new[0])
    assert _text(_accept(new[1])) == "" and _text(_reject(new[1])) == "Drop this."


def test_removed_block_is_deleted_with_its_paragraph_mark(tmp_path):
    def build(d):
        d.add_paragraph("Keep this.")
        d.add_paragraph("Drop this.")

    def edit(t):
        return "\n".join(line for line in t.splitlines() if "Drop this." not in line)

    _, new = _round_trip(tmp_path, build, edit, _rev())
    assert _deleted_mark(new[1]) and _text(_reject(new[1])) == "Drop this."
    assert _text(_accept(new[1])) == ""


def test_quote_characters_are_compared_exactly(tmp_path):
    _, new = _round_trip(
        tmp_path,
        lambda d: d.add_paragraph("A “quoted” word."),
        lambda t: t.replace("“", '"').replace("”", '"'),
        _rev(),
    )
    (p,) = new
    assert _text(_accept(p)) == 'A "quoted" word.'
    assert _text(_reject(p)) == "A “quoted” word."


def _revisions(p):
    return [e for e in p.iter(qn("w:ins"), qn("w:del")) if e.getparent().tag != qn("w:rPr")]


def test_markdown_escapes_round_trip_without_revisions(tmp_path):
    text = r"a*b _c_ x|y back\slash `tick` [1] **not bold**"

    def build(d):
        d.add_paragraph(text)
        d.add_table(rows=1, cols=1).rows[0].cells[0].paragraphs[0].add_run("p|q*r")

    _, new = _round_trip(tmp_path, build, lambda t: t, _rev())
    assert _text(new[0]) == text
    body = new[0].getparent()
    assert not [e for e in body.iter(qn("w:ins"), qn("w:del"))]


def test_escaped_characters_render_literally_when_the_paragraph_changes(tmp_path):
    _, new = _round_trip(
        tmp_path,
        lambda d: d.add_paragraph(r"Rated 5* old | 2\3."),
        lambda t: t.replace("old", "new"),
        _rev(),
    )
    assert _text(_accept(new[0])) == r"Rated 5* new | 2\3."


def test_escaped_text_reads_back_as_itself():
    from academia.documents.markdown import escape_inline, inline_spans

    for s in ("plain", r"a\b*c|d`e_f", "**x**", "\\\\", "costs $5", "==hl== [l](u)"):
        assert "".join(t for t, _ in inline_spans(escape_inline(s))) == s


def test_whitespace_only_hunks_keep_the_original_runs(tmp_path):
    _, new = _round_trip(
        tmp_path,
        lambda d: d.add_paragraph("One  two three.  Four five six."),
        lambda t: (
            t.replace("One  two", "One two")
            .replace("three.  Four", "three. Four")
            .replace("six", "seven")
        ),
        _rev(),
    )
    (p,) = new
    dels = "".join(t.text for t in p.iter(qn("w:delText")))
    ins = "".join(t.text for i in p.iter(qn("w:ins")) for t in i.iter(qn("w:t")))
    assert (dels, ins) == ("six", "seven")
    assert _text(_reject(p)) == "One  two three.  Four five six."


def test_whitespace_presence_only_hunk_is_no_revision(tmp_path):
    _, new = _round_trip(
        tmp_path,
        lambda d: d.add_paragraph("Value is 5 % here, old."),
        lambda t: t.replace("5 %", "5%").replace("old", "new"),
        _rev(),
    )
    (p,) = new
    dels = "".join(t.text for t in p.iter(qn("w:delText")))
    assert dels == "old"


def _refs(d):
    d.add_paragraph("Intro text one.")
    d.add_paragraph("References")
    d.add_paragraph("[1] A. Author, Old title, 2020.")
    d.add_paragraph("Appendix", style="Heading 1")
    d.add_paragraph("Tail text one.")


def _refs_edit(t):
    return t.replace("one", "two").replace("Old title", "New title")


def test_block_section_rewrites_whole_paragraphs_only_inside_it(tmp_path):
    rev = Revision(author="A", when=WHEN, block_sections=("references",))
    _, new = _round_trip(tmp_path, _refs, _refs_edit, rev)
    intro, _, ref, _, tail = new
    assert "".join(t.text for t in ref.iter(qn("w:delText"))) == "[1] A. Author, Old title, 2020."
    assert len([e for e in _revisions(ref) if e.tag == qn("w:del")]) >= 1
    assert _text(_accept(ref)) == "[1] A. Author, New title, 2020."
    for p in (intro, tail):
        assert "".join(t.text for t in p.iter(qn("w:delText"))) == "one"


def test_cli_block_section_option(tmp_path):
    path = tmp_path / "P.docx"
    doc = Document()
    _refs(doc)
    doc.save(path)
    md = tmp_path / "p.md"
    md.write_text(_refs_edit(extract.anchor_and_transcribe(str(path))), encoding="utf-8")
    out = tmp_path / "o.docx"
    args = ["render", str(md), str(path), str(out), "--author", "A"]
    assert main(["docx", *args, "--block-section", "REFERENCES"]) == 0
    dels = [t.text for t in Document(out).element.body.iter(qn("w:delText"))]
    assert "[1] A. Author, Old title, 2020." in "".join(dels)


_WORDS = " ".join(f"word{chr(97 + i % 26)}{'x' * (i // 26)}" for i in range(100)) + "."


def _page_break_run(d, text):
    """One run with a rendered page-break marker, as Word writes after layout."""
    p = d.add_paragraph()
    r = p.add_run()
    r.font.size = 200000
    r._r.append(parse_xml(f"<w:lastRenderedPageBreak {nsdecls('w')}/>"))
    r._r.append(parse_xml(f"<w:t {nsdecls('w')}>{text}</w:t>"))


@pytest.mark.parametrize("marker", [False, True])
def test_one_word_change_in_a_long_run_is_one_deletion_and_one_insertion(tmp_path, marker):
    def build(d):
        if marker:
            _page_break_run(d, _WORDS)
        else:
            d.add_paragraph().add_run(_WORDS).font.size = 200000

    _, new = _round_trip(tmp_path, build, lambda t: t.replace("wordm ", "prewordm "), _rev())
    (p,) = new
    revs = _revisions(p)
    assert [r.tag for r in revs] == [qn("w:del"), qn("w:ins")]
    assert "".join(t.text for t in revs[0].iter(qn("w:delText"))) == "wordm"
    assert _text(revs[1]) == "prewordm"
    plain = [r for r in p.findall(qn("w:r"))]
    assert "".join(_text(r) for r in plain) == _WORDS.replace("wordm ", " ")
    assert all(r.find(f".//{qn('w:sz')}") is not None for r in p.iter(qn("w:r")))
    assert _text(_accept(p)) == _WORDS.replace("wordm ", "prewordm ")
    assert _text(_reject(p)) == _WORDS


def test_adjacent_changed_words_merge_into_one_revision_each(tmp_path):
    _, new = _round_trip(
        tmp_path,
        lambda d: _page_break_run(d, "Keep alpha beta gamma here."),
        lambda t: t.replace("alpha beta gamma", "one two three"),
        _rev(),
    )
    (p,) = new
    revs = _revisions(p)
    assert [r.tag for r in revs] == [qn("w:del"), qn("w:ins")]
    assert len(revs[1].findall(qn("w:r"))) == 1
    assert _text(_accept(p)) == "Keep one two three here."
    assert _text(_reject(p)) == "Keep alpha beta gamma here."


def test_audit_reports_revised_share_per_paragraph(tmp_path):
    from .revision_audit import audit

    path = tmp_path / "Paper.docx"
    doc = Document()
    _page_break_run(doc, _WORDS)
    doc.add_paragraph("Untouched.")
    doc.save(path)
    md = tmp_path / "paper.md"
    text = extract.anchor_and_transcribe(str(path)).replace("wordm ", "prewordm ")
    md.write_text(text, encoding="utf-8")
    out = tmp_path / "out.docx"
    render.render(str(md), str(path), str(out), revision=_rev())
    (row,) = audit(out)
    assert (row.revised, row.elements) == (len("wordm") + len("prewordm"), 2)
    assert row.ratio < 0.05
