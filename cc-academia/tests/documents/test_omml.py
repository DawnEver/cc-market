"""documents.omml: the LaTeX -> Office Math route shared by Word and PowerPoint."""

import pytest

from conftest import extra

pytest.importorskip(**extra("docx"))

from academia.core.errors import UsageError
from academia.documents import omml
from academia.documents.ooxml import qn


def test_xsl_is_found_through_the_environment_variable(tmp_path, monkeypatch):
    xsl = tmp_path / "MML2OMML.XSL"
    xsl.write_text("<xsl/>", encoding="utf-8")
    monkeypatch.setenv("ACADEMIA_MML2OMML", str(xsl))
    assert omml.find_xsl() == xsl


def test_split_math_inline_display_and_escaped_dollar():
    assert omml.split_math(r"a $x$ costs \$5") == [
        ("text", "a "),
        ("inline", "x"),
        ("text", " costs $5"),
    ]
    assert omml.split_math("$$E=mc^2$$") == [("display", "E=mc^2")]
    with pytest.raises(UsageError, match="unbalanced"):
        omml.split_math("a $x")


@pytest.mark.skipif(omml.find_xsl() is None, reason="MML2OMML.XSL (Microsoft Office) not found")
def test_word_equation_inline_and_display():
    assert omml.word_equation(r"\frac{a}{b}").tag == qn("m:oMath")
    para = omml.word_equation("x^2", display=True)
    assert para.tag == qn("m:oMathPara")
    assert para[0].tag == qn("m:oMath")
