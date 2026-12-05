"""The one OOXML namespace table of cc-academia: every Office module (docx, slides, omml) builds its
element and attribute names here, so a namespace URI is written once."""

from __future__ import annotations

__all__ = ["NS", "qn"]

#: prefix -> namespace URI, as Word and PowerPoint write them.
NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "m": "http://schemas.openxmlformats.org/officeDocument/2006/math",
    "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
    "a14": "http://schemas.microsoft.com/office/drawing/2010/main",
    "mml": "http://www.w3.org/1998/Math/MathML",
    "xml": "http://www.w3.org/XML/1998/namespace",
}


def qn(tag: str) -> str:
    """``"w:p"`` -> ``"{<w uri>}p"`` (Clark notation, what lxml matches)."""
    prefix, _, local = tag.partition(":")
    try:
        return f"{{{NS[prefix]}}}{local}"
    except KeyError:
        raise KeyError(f"unknown OOXML prefix {prefix!r} in {tag!r}: add it to ooxml.NS") from None
