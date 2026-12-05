"""docx render writes $...$ and $$...$$ as native Word equations (documents.omml)."""

import pytest

pytest.importorskip("docx", reason="the docx extra is not installed")

from docx import Document

from academia.documents import omml
from academia.documents.docx import extract, render
from academia.documents.ooxml import qn

pytestmark = pytest.mark.skipif(omml.find_xsl() is None, reason="MML2OMML.XSL not found")


def _render(tmp_path, body, revision=None):
    template = tmp_path / "t.docx"
    doc = Document()
    doc.add_paragraph("Old text.")
    doc.save(template)
    md = tmp_path / "t.md"
    md.write_text(extract.anchor_and_transcribe(str(template)) + body, encoding="utf-8")
    out = tmp_path / "out.docx"
    render.render(str(md), str(template), str(out), revision)
    return Document(out).element.body


def test_inline_and_display_equations_become_office_math(tmp_path):
    body = _render(tmp_path, "\nLoss $P = I^2 R$ in copper.\n\n" + r"$$k = \frac{a}{b}$$" + "\n")
    paras = body.findall(qn("w:p"))
    inline = next(p for p in paras if p.find(qn("m:oMath")) is not None)
    assert "Loss " in "".join(t.text for t in inline.iter(qn("w:t")))
    display = next(p for p in paras if p.find(qn("m:oMathPara")) is not None)
    assert display.find(f".//{qn('m:f')}") is not None


def test_an_escaped_dollar_is_text(tmp_path):
    body = _render(tmp_path, "\n" + r"It costs \$5 and \$6." + "\n")
    assert body.find(f".//{qn('m:oMath')}") is None
    texts = ["".join(t.text for t in p.iter(qn("w:t"))) for p in body.iter(qn("w:p"))]
    assert "It costs $5 and $6." in texts
