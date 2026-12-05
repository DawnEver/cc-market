"""A clean render is the tracked render with every revision accepted: one sync path, the two
renders differ only in revision markup."""

import base64
import copy
import datetime

import pytest

from conftest import extra

pytest.importorskip(**extra("docx"))

from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn

from academia.documents.docx import extract, render
from academia.documents.docx.revisions import Revision

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)
MATH = f"<m:oMath {nsdecls('m', 'w')}><m:r><m:t>{{}}</m:t></m:r></m:oMath>"


def _template(tmp_path):
    png = tmp_path / "fig.png"
    png.write_bytes(PNG)
    doc = Document()
    p = doc.add_paragraph("A winding with ")
    p._p.append(parse_xml(MATH.format("m")))
    p.add_run(" phases, ")
    p._p.append(parse_xml(MATH.format("Q")))
    p.add_run(" slots and trailing space ")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Head"
    table.cell(0, 1).text = "Value"
    cell = table.cell(1, 0)
    cell.paragraphs[0].text = "First line"
    cell.add_paragraph("second line")
    table.cell(1, 1).text = "42"
    fig = doc.add_paragraph()
    fig.add_run().add_picture(str(png))
    fig.add_run("\t")
    fig.add_run().add_picture(str(png))
    doc.add_paragraph("(a) left view\t(b) right view")
    doc.add_paragraph("Fig. 1. Two views.")
    doc.add_paragraph("The old claim stands.")
    path = tmp_path / "t.docx"
    doc.save(path)
    return path


def _accept_all(body):
    body = copy.deepcopy(body)
    for tr in list(body.iter(qn("w:tr"))):
        if tr.find(f"{qn('w:trPr')}/{qn('w:del')}") is not None:
            tr.getparent().remove(tr)
    for d in list(body.iter(qn("w:del"))):
        if d.getparent().tag not in (qn("w:rPr"), qn("w:trPr")):
            d.getparent().remove(d)
    for i in list(body.iter(qn("w:ins"))):
        if i.getparent().tag in (qn("w:rPr"), qn("w:trPr")):
            continue
        for child in list(i):
            i.addprevious(child)
        i.getparent().remove(i)
    for p in list(body.iter(qn("w:p"))):
        if p.find(f"{qn('w:pPr')}/{qn('w:rPr')}/{qn('w:del')}") is not None:
            nxt = p.getnext()
            kids = [c for c in p if c.tag != qn("w:pPr")]
            if nxt is not None and nxt.tag == qn("w:p"):
                ppr = nxt.find(qn("w:pPr"))
                at = 0 if ppr is None else 1
                for k, c in enumerate(kids):
                    nxt.insert(at + k, c)
            p.getparent().remove(p)
    return body


def _shape(body):
    """Text (spaces kept), paragraph structure, equations and drawings, block by block."""
    out = []
    for blk in body:
        if blk.tag == qn("w:tbl"):
            out.append(
                [
                    [[_ptext(p) for p in tc.iter(qn("w:p"))] for tc in tr.iter(qn("w:tc"))]
                    for tr in blk.iter(qn("w:tr"))
                ]
            )
        elif blk.tag == qn("w:p"):
            out.append(_ptext(blk))
    return out


def _ptext(p):
    return (
        "".join(t.text or "" for t in p.iter(qn("w:t"), qn("m:t"))),
        len(list(p.iter(qn("m:oMath")))),
        len(list(p.iter(qn("w:drawing")))),
    )


def test_clean_render_equals_the_accepted_tracked_render(tmp_path):
    template = _template(tmp_path)
    md = tmp_path / "t.md"
    md.write_text(
        extract.anchor_and_transcribe(str(template)).replace("old claim", "new claim"),
        encoding="utf-8",
    )
    rev = Revision("Ada", datetime.datetime(2026, 12, 5, tzinfo=datetime.UTC))
    tracked, clean = tmp_path / "tracked.docx", tmp_path / "clean.docx"
    render.render(str(md), str(template), str(tracked), rev)
    render.render(str(md), str(template), str(clean), None)

    clean_body = Document(clean).element.body
    assert _shape(clean_body) == _shape(_accept_all(Document(tracked).element.body))
    assert len(list(clean_body.iter(qn("m:oMath")))) == 2
    assert len(list(clean_body.iter(qn("w:drawing")))) == 2
    assert not list(clean_body.iter(qn("w:ins"))) and not list(clean_body.iter(qn("w:del")))
    assert "new claim" in str(_shape(clean_body))
