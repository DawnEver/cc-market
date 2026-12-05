"""LaTeX math in text -> Office Math (OMML), shared by Word (docx) and PowerPoint (slides).

`$...$` is an inline equation, a whole paragraph `$$...$$` a display equation, `\\$` a literal
dollar. Route: LaTeX -> MathML (latex2mathml) -> OMML (Office's own MML2OMML.XSL, the converter
Word and PowerPoint use). Each host wraps the `<m:oMath>` its own way: PowerPoint in an
`mc:AlternateContent` (`slides.lib.equation`), Word among a paragraph's runs (`word_equation`).
Malformed input is a hard error: an equation never silently degrades to plain text.
"""

import re
from functools import lru_cache
from pathlib import Path

from lxml import etree

from academia.core import environment
from academia.documents.ooxml import NS, qn

MATH_FONT = "Cambria Math"
XSL_ENV = "ACADEMIA_MML2OMML"
XSL_CANDIDATES = (
    r"C:\Program Files\Microsoft Office\root\Office16\MML2OMML.XSL",
    r"C:\Program Files (x86)\Microsoft Office\root\Office16\MML2OMML.XSL",
    r"C:\Program Files\Microsoft Office\Office16\MML2OMML.XSL",
    "/Applications/Microsoft Word.app/Contents/Resources/mathml2omml.xsl",
)
_TOKEN = re.compile(r"\\\$|\$\$|\$")


def find_xsl():
    """Path of MML2OMML.XSL ($ACADEMIA_MML2OMML first), or None."""
    for c in (environment.path(XSL_ENV), *XSL_CANDIDATES):
        if c and Path(c).is_file():
            return Path(c)
    return None


@lru_cache(maxsize=1)
def _transform():
    xsl = find_xsl()
    if xsl is None:
        raise ValueError(
            f"equations need Office's MML2OMML.XSL: install Microsoft Office or set {XSL_ENV}"
        )
    return etree.XSLT(etree.parse(str(xsl)))


def split_math(line):
    """[(kind, text)] with kind 'text' | 'inline' | 'display'. Raises ValueError on a stray $."""
    parts, buf, pos, open_tok = [], "", 0, None
    for mt in _TOKEN.finditer(line):
        buf += line[pos : mt.start()]
        pos = mt.end()
        tok = mt.group()
        if tok == "\\$":
            buf += tok if open_tok else "$"
            continue
        if open_tok is None:
            if buf:
                parts.append(("text", buf))
            buf, open_tok = "", tok
        elif tok == open_tok:
            if not buf.strip():
                raise ValueError(f"empty equation in {line!r}")
            parts.append(("display" if tok == "$$" else "inline", buf.strip()))
            buf, open_tok = "", None
        else:
            raise ValueError(f"mismatched $ / $$ in {line!r}")
    if open_tok:
        raise ValueError(f"unbalanced {open_tok} in {line!r} (write \\$ for a literal dollar)")
    buf += line[pos:]
    if buf:
        parts.append(("text", buf))
    if any(k == "display" for k, _ in parts) and len(parts) > 1:
        raise ValueError(f"$$...$$ must be a whole paragraph: {line!r}")
    return parts


def _spaces_to_text(mathml):
    r"""MML2OMML drops <mspace>; \quad, \, ... survive as em / four-per-em / thin spaces."""
    for sp in list(mathml.iter(qn("mml:mspace"))):
        width = sp.get("width", "0em")
        em = float(width[:-2]) if width.endswith("em") else 0.0
        text = "\u2003" * int(em)
        rest = em - int(em)
        text += "\u2005" if rest >= 0.25 else "\u2009" if rest >= 0.1 else ""
        if not text:
            sp.getparent().remove(sp)
            continue
        mtext = etree.Element(qn("mml:mtext"))
        mtext.text = text
        mtext.tail = sp.tail
        sp.getparent().replace(sp, mtext)


def latex_to_omml(latex):
    """LaTeX -> <m:oMath>. Raises ValueError for LaTeX latex2mathml cannot parse."""
    from latex2mathml.converter import convert

    try:
        mathml = etree.fromstring(convert(latex).encode())
    except Exception as e:  # latex2mathml raises its own exception zoo
        raise ValueError(f"bad LaTeX {latex!r}: {type(e).__name__} {e}".rstrip()) from e
    for el in mathml.iter():
        if el.text and el.text.startswith("\\"):
            raise ValueError(f"bad LaTeX {latex!r}: unknown command {el.text}")
    _spaces_to_text(mathml)
    omath = _transform()(mathml).getroot()
    if omath is None or omath.tag != qn("m:oMath"):
        raise ValueError(f"bad LaTeX {latex!r}: MML2OMML produced no equation")
    return omath


def word_equation(latex, display=False):
    """The Word form of an equation: an `<m:oMath>` to sit among a w:p's runs, or for a display
    equation an `<m:oMathPara>` holding it (the paragraph then holds nothing else)."""
    omath = latex_to_omml(latex)
    if not display:
        return omath
    para = etree.Element(qn("m:oMathPara"), nsmap={"m": NS["m"]})
    para.append(omath)
    return para
