"""docx → markdown transcript with patch-back anchors.

Transcribes every body block (paragraphs, lists, tables) of a .docx into a
markdown working copy, and stamps an invisible bookmark pair (`ccxN`, `anchors`) around
each block in the docx so `academia docx render` can later patch content back into the
original template without disturbing its layout/styles. The transcript grammar is
`transcript` (lines) over `documents.markdown` (inline spans and escapes). Equations already in
the document are kept by render but not transcribed.

Usage:  academia docx extract <input.docx> [output.md]
"""

import os
import re

from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph

from academia.documents.docx import anchors, transcript
from academia.documents.markdown import inline_markup
from academia.documents.ooxml import qn

# heading style names python-docx exposes as 'Heading 1'..'Heading 9'
HEADING_RE = re.compile(r"^Heading\s*([1-9])$", re.I)
_CODE_FACES = ("Courier", "Consolas", "Monaco")


def _iter_runs_in_order(p_elm):
    """Yield w:r runs and w:hyperlink blocks in true document order.
    w:ins (track-changes insertions) and w:fldSimple (a simple field, read as its result text)
    are transparent — their runs are yielded in place."""
    for child in p_elm.iterchildren():
        if child.tag in (qn("w:r"), qn("w:hyperlink")):
            yield child
        elif child.tag in (qn("w:ins"), qn("w:fldSimple")):
            for r in child.iterchildren():
                if r.tag in (qn("w:r"), qn("w:hyperlink")):
                    yield r


def _run_text(r_elm):
    return "".join(t.text or "" for t in r_elm.findall(qn("w:t")))


def _run_format(r_elm):
    """The inline format of a run: "" plain, "b", "i", "code", or "hl", "hl+b", "hl+i", "hl+code"
    for a yellow highlight (`==text==`)."""
    rpr = r_elm.find(qn("w:rPr"))
    if rpr is None:
        return ""
    fonts = [f.get(qn("w:ascii")) or "" for f in rpr.findall(qn("w:rFonts"))]
    if rpr.find(qn("w:b")) is not None:
        fmt = "b"
    elif rpr.find(qn("w:i")) is not None:
        fmt = "i"
    elif any(face in f for f in fonts for face in _CODE_FACES):
        fmt = "code"
    else:
        fmt = ""
    hl = rpr.find(qn("w:highlight"))
    if hl is not None and (hl.get(qn("w:val")) or "yellow") == "yellow":
        return f"hl+{fmt}" if fmt else "hl"
    return fmt


def _spans(elm, part):
    """[(text, format)] of a run or hyperlink; a hyperlink is one ("link", url) span."""
    if elm.tag == qn("w:hyperlink"):
        rid = elm.get(qn("r:id"))
        url = ""
        if rid and part is not None:
            rel = part.rels[rid]
            url = rel.target_ref if rel is not None else ""
        inner = [s for r in elm.findall(qn("w:r")) for s in _spans(r, part)]
        if url:
            return [("".join(t for t, _ in inner), ("link", url))]
        return inner
    text = _run_text(elm)
    return [(text, _run_format(elm))] if text else []


def paragraph_markup(p):
    """A paragraph's inline Markdown, hyperlinks included. Adjacent runs with identical formatting
    are merged first (Word splits bold text into per-space runs, which would otherwise produce
    `****`)."""
    merged = []
    for elm in _iter_runs_in_order(p._p):
        for text, fmt in _spans(elm, p.part):
            if merged and merged[-1][1] == fmt:
                merged[-1] = (merged[-1][0] + text, fmt)
            else:
                merged.append((text, fmt))
    return inline_markup(merged)


def _list_info(p):
    """Return (numid, ilvl) if paragraph is in a numbered/bulleted list."""
    ppr = p._p.find(qn("w:pPr"))
    if ppr is None:
        return None
    numpr = ppr.find(qn("w:numPr"))
    if numpr is None:
        return None
    ilvl = numpr.find(qn("w:ilvl"))
    numid = numpr.find(qn("w:numId"))
    return (
        numid.get(qn("w:val")) if numid is not None else None,
        int(ilvl.get(qn("w:val")) or 0) if ilvl is not None else 0,
    )


def _num_format(doc, numid):
    """Is list numbering decimal (ordered) or bullet? Walks numbering part."""
    try:
        numbering = doc.part.numbering_part.numbering_definitions
        num_el = None
        for n in numbering.findall(qn("w:num")):
            if n.get(qn("w:numId")) == numid:
                num_el = n
                break
        if num_el is None:
            return "bullet"
        abs_id = num_el.find(qn("w:abstractNumId")).get(qn("w:val"))
        for an in numbering.findall(qn("w:abstractNum")):
            if an.get(qn("w:abstractNumId")) == abs_id:
                lvl = an.find(qn("w:lvl"))
                if lvl is not None:
                    fmt = lvl.find(qn("w:numFmt"))
                    if fmt is not None and fmt.get(qn("w:val")) == "decimal":
                        return "decimal"
                break
    except (NotImplementedError, AttributeError):
        # no numbering part (python-docx cannot synthesize one), or a w:num / w:abstractNum
        # missing its required child: the list has no readable format, so it reads as bullets
        return "bullet"
    return "bullet"


def table_rows(table):
    """Grid-indexed rows of cell markup: row.cells is indexed by grid column, so merged
    cells (gridSpan / vMerge) appear repeated at every spanned position —
    md ↔ docx map 1:1 positionally with no dedup."""
    rows = []
    for row in table.rows:
        cells = []
        for cell in row.cells:
            texts = [paragraph_markup(p) for p in cell.paragraphs]
            cells.append(" ".join(t for t in texts if t.strip()).strip())
        rows.append(cells)
    return rows


def _header_footer_blocks(doc):
    """Section header/footer paragraphs with text: [(label, paragraph)]."""
    blocks = []
    for label, container in anchors.headers_footers(doc):
        for p in container.paragraphs:
            if paragraph_markup(p).strip():
                blocks.append((label, p))
    return blocks


def _heading_level(p_elm):
    pstyle = p_elm.find(f"{qn('w:pPr')}/{qn('w:pStyle')}")
    m = HEADING_RE.match((pstyle.get(qn("w:val")) or "") if pstyle is not None else "")
    return int(m.group(1)) if m else None


def anchor_and_transcribe(docx_path):
    """Stamp a `ccxN` bookmark pair on every block of the docx (saved in place) and return the
    Markdown transcript that carries the same anchors."""
    doc = Document(docx_path)
    body_elm = doc.element.body
    used_ids = anchors.existing(body_elm)
    anchors_added = False
    out = [*transcript.title(os.path.basename(docx_path)), ""]

    # headers/footers first (transcript only; rendered back on patch)
    header_footer = _header_footer_blocks(doc)
    for label, p in header_footer:
        aid = anchors.anchor_paragraph(body_elm, p._p, used_ids)
        anchors_added = True
        out.append(transcript.header_line(label, aid, paragraph_markup(p)))
    if header_footer:
        out.append("")

    for child in body_elm.iterchildren():
        if child.tag == qn("w:p"):
            p = Paragraph(child, doc)
            # the inline-md rendering (ins-aware) is the emptiness test — p.text misses runs
            # inside w:ins (track-changes) elements
            text = paragraph_markup(p)
            aid = anchors.anchor_paragraph(body_elm, child, used_ids)
            anchors_added = True
            if not text.strip():
                out += [anchors.comment(aid), ""]
                continue
            level, li = _heading_level(child), _list_info(p)
            if level:
                out.append(transcript.heading_line(level, aid, text))
            elif li is not None:
                numid, ilvl = li
                ordered = _num_format(doc, numid) == "decimal"
                out.append(transcript.list_line(ilvl, ordered, aid, text))
            else:
                out.append(transcript.paragraph_line(aid, text))
            out.append("")
        elif child.tag == qn("w:tbl"):
            aid = anchors.anchor_block(body_elm, child, used_ids)
            anchors_added = True
            out.append(anchors.comment(aid))
            out.extend(transcript.table_lines(table_rows(Table(child, doc))))
            out.append("")
    if anchors_added:
        doc.save(docx_path)  # persist the ccxN bookmarks into the docx
    return "\n".join(out).rstrip() + "\n"
