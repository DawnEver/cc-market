"""One OOXML namespace table: every Clark name the Office modules build comes from documents.ooxml."""

import re
from pathlib import Path

import pytest

import academia
from academia.documents import ooxml
from conftest import extra

SRC = Path(academia.__file__).parent


def test_qn_expands_a_prefixed_tag_to_its_clark_name():
    assert ooxml.qn("w:p") == "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p"
    assert (
        ooxml.qn("m:oMath") == "{http://schemas.openxmlformats.org/officeDocument/2006/math}oMath"
    )
    assert ooxml.qn("xml:space") == "{http://www.w3.org/XML/1998/namespace}space"


def test_qn_rejects_an_unknown_prefix_naming_the_table():
    with pytest.raises(KeyError, match=r"ooxml.NS"):
        ooxml.qn("zz:p")


@pytest.mark.parametrize(("name", "library"), [("docx", "docx"), ("slides", "pptx")])
def test_table_agrees_with_the_office_libraries(name, library):
    ns = pytest.importorskip(**extra(name, module=f"{library}.oxml.ns"))
    table = ns._nsmap if library == "pptx" else ns.nsmap  # pptx exposes nsmap() as a function
    for prefix, uri in table.items():
        if prefix in ooxml.NS:
            assert ooxml.NS[prefix] == uri, prefix


def test_no_namespace_uri_is_written_outside_the_table():
    uri = re.compile(r"schemas\.(openxmlformats|microsoft)\.com?|w3\.org/1998/Math")
    offenders = [
        f"{p.relative_to(SRC).as_posix()}:{i}"
        for p in sorted(SRC.rglob("*.py"))
        if p.name != "ooxml.py"
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
        if uri.search(line)
    ]
    assert offenders == [], "namespace URIs belong in documents/ooxml.py NS: " + ", ".join(
        offenders
    )


def test_office_modules_take_qn_from_ooxml_not_the_libraries():
    lib_qn = re.compile(r"from (docx|pptx)\.oxml\.ns import")
    offenders = [
        p.relative_to(SRC).as_posix()
        for p in sorted(SRC.rglob("*.py"))
        if lib_qn.search(p.read_text(encoding="utf-8"))
    ]
    assert offenders == [], "use academia.documents.ooxml.qn: " + ", ".join(offenders)
