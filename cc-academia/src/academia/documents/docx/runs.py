"""Building Word runs from inline Markdown spans, and the text helpers the sync and the revisions share."""

import copy
import re

from docx.opc.constants import RELATIONSHIP_TYPE as RT

from academia.documents import omml
from academia.documents.markdown import inline_spans
from academia.documents.ooxml import qn

#: Span formats written as Office Math rather than runs.
MATH = ("math", "display")


_MD_FORMAT_TAGS = ("w:b", "w:bCs", "w:i", "w:iCs", "w:highlight")


def make_element(elm, tag, attrs=None):
    e = elm.makeelement(qn(tag), attrs or {})
    return e


def new_run(paragraph, text, fmt, link_part, rev):
    """Append one run. A `rev` wraps the run in a w:ins revision."""
    elm = paragraph._p
    if fmt in MATH:  # an equation is written as is; Word tracks math runs, not whole equations
        elm.append(equation(text, fmt))
        return
    holder = elm
    if rev is not None:
        holder = rev.mark(elm, "w:ins")
        elm.append(holder)
    holder.append(make_run(elm, text, fmt, link_part))


def make_run(elm, text, fmt, link_part, base_rpr=None):
    """One run (inside a w:hyperlink for a link) carrying inline-markdown `fmt`. A `base_rpr`
    (the neighbouring run's formatting) is copied first; the markdown then decides bold,
    italic, highlight and code. w:t keeps leading/trailing spaces with xml:space="preserve" —
    without it Word silently drops run-boundary spaces (e.g. 'adding ==GBP 200,000== by' →
    'addingGBP…by')."""
    run = make_element(elm, "w:r")
    outer = run
    if isinstance(fmt, tuple) and fmt[0] == "link":
        rel = link_part.relate_to(fmt[1], RT.HYPERLINK, is_external=True)
        outer = make_element(elm, "w:hyperlink", {qn("r:id"): rel.rId})
        outer.append(run)
        fmt = ""
    rpr = copy.deepcopy(base_rpr) if base_rpr is not None else make_element(elm, "w:rPr")
    for tag in _MD_FORMAT_TAGS:
        for e in rpr.findall(qn(tag)):
            rpr.remove(e)
    hl = fmt in ("hl", "hl+b", "hl+i", "hl+code")
    sub = fmt[3:] if hl else fmt
    if hl:
        rpr.append(make_element(elm, "w:highlight", {qn("w:val"): "yellow"}))
    if sub == "b":
        rpr.append(make_element(elm, "w:b"))
    elif sub == "i":
        rpr.append(make_element(elm, "w:i"))
    elif sub == "code":
        for e in rpr.findall(qn("w:rFonts")):
            rpr.remove(e)
        rpr.append(
            make_element(elm, "w:rFonts", {qn("w:ascii"): "Consolas", qn("w:hAnsi"): "Consolas"})
        )
    if len(rpr):
        run.append(rpr)
    t = make_element(elm, "w:t")
    t.text = text
    if text != text.strip():
        t.set(qn("xml:space"), "preserve")
    run.append(t)
    return outer


def plain_text(elm):
    """Concatenated text of all w:t under elm (template current content)."""
    return "".join(t.text or "" for t in elm.iter(qn("w:t")))


def md_plain(text):
    """Strip inline markdown markers from an md block's text so it can be
    compared with the template's plain text. Without this, every block whose
    md carries `**bold**`/`==highlight==`/link markers looks "changed" and
    gets rewritten (and revision-marked) even though the text is identical."""
    return "".join(t for t, _ in inline_spans(text))


def norm_ws(s):
    """Collapse whitespace runs so unchanged template text isn't misjudged as
    changed: the docx carries double spaces and NBSP that the md copy writes as
    single spaces. Every other character (curly vs straight quotes, dashes) is
    compared exactly — changing one is a real edit."""
    return re.sub(r"\s+", " ", s).strip()


def has_bold(elm):
    return any(
        r.find(qn("w:rPr")) is not None and r.find(qn("w:rPr")).find(qn("w:b")) is not None
        for r in elm.iter(qn("w:r"))
    )


def equation(text, fmt):
    """The Word equation of a math span (`fmt` "math" inline, "display" a whole paragraph)."""
    return omml.word_equation(text, display=fmt == "display")
