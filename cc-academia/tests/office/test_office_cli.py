"""The CLI reaches the library: extract, edit, render with revisions; and a missing extra is named."""

from __future__ import annotations

import pytest

pytest.importorskip("docx", reason="the docx extra is not installed")

from docx import Document
from docx.oxml.ns import qn

from academia.cli import main
from academia.core import extras, paths


def test_extract_then_render_writes_revisions_by_the_author(tmp_path):
    template = tmp_path / "Form.docx"
    doc = Document()
    doc.add_paragraph("Original")
    doc.save(template)

    assert main(["docx", "extract", str(template)]) == 0
    md = template.with_suffix(".md")
    md.write_text(md.read_text(encoding="utf-8").replace("Original", "Changed"), encoding="utf-8")
    out = tmp_path / "out" / "Form-new.docx"
    assert main(["docx", "render", str(md), str(template), str(out), "--author", "Agent"]) == 0

    body = Document(out).element.body
    inserted = body.findall(".//" + qn("w:ins"))
    assert inserted and inserted[0].get(qn("w:author")) == "Agent"


def test_render_onto_the_template_is_a_usage_error(tmp_path):
    template = tmp_path / "Form.docx"
    Document().save(template)
    main(["docx", "extract", str(template)])
    assert (
        main(["docx", "render", str(template.with_suffix(".md")), str(template), str(template)])
        == 2
    )


def test_missing_extra_names_the_extra(monkeypatch, capsys):
    monkeypatch.setitem(extras.MODULES, "docx", "academia_no_such_module")
    assert main(["docx", "pdf", "x.docx"]) == 2
    err = capsys.readouterr().err
    assert "--extra docx" in err and str(paths.plugin_root()) in err
