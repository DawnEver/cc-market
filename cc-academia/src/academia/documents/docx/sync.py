"""Writing a transcript block into the document: a paragraph's runs, a table's cells and rows, and
blocks the transcript adds. With a `Revision` every change is a tracked change; unchanged blocks are
left untouched."""

import copy
import os

from academia.core.errors import UsageError
from academia.documents.docx.revisions import delete_paragraph, diff_paragraph, replace_block
from academia.documents.docx.runs import has_bold, md_plain, new_run, norm_ws, plain_text
from academia.documents.markdown import inline_spans
from academia.documents.ooxml import qn


def _unchanged(template_elm, md_text):
    """Same plain text (whitespace/quote-normalised) AND no formatting the
    md adds that the template text doesn't carry. The second clause keeps
    answer marks like "Select one: Yes / **No**" — same text, but the bold
    is an intentional change — while template headings (already bold in the
    docx) and untouched instruction lines stay pristine."""
    if norm_ws(plain_text(template_elm)) != norm_ws(md_plain(md_text)):
        return False
    adds_bold = any(f in ("b", "hl+b") for _, f in inline_spans(md_text))
    return not (adds_bold and not has_bold(template_elm))


def set_paragraph_md(p, text, link_part, rev=None, granularity=None):
    """Replace a paragraph's runs with parsed inline markdown.
    Keeps w:pPr and any ccx bookmark pair (the round-trip anchors).
    With a `rev`, blocks whose content is unchanged are left untouched (no
    revision); a changed block is diffed word by word (`granularity`, default
    `rev.granularity`, "word") or is one w:del of all its old runs beside one w:ins
    of the new ones ("block").
    Without one, the old runs are simply replaced."""
    elm = p._p
    if rev is not None and _unchanged(elm, text):
        return  # unchanged — template text stays pristine, no revision
    if rev is not None and not norm_ws(md_plain(text)):
        delete_paragraph(elm, rev)
        return
    if rev is not None and (granularity or rev.granularity) == "word":
        diff_paragraph(elm, text, link_part, rev)
        return
    if rev is not None:
        replace_block(elm, text, link_part, rev)
        return
    for child in list(elm):
        if child.tag not in (qn("w:pPr"), qn("w:bookmarkStart"), qn("w:bookmarkEnd")):
            elm.remove(child)
    for text_i, fmt in inline_spans(text):
        new_run(p, text_i, fmt, link_part, None)


def _cell_plain(cell):
    """All paragraphs of a cell joined — a template cell can hold one
    sentence split across several paragraphs (e.g. the T&D description),
    so comparing only paras[0] would misjudge it as changed."""
    return " ".join(plain_text(p._p) for p in cell.paragraphs)


def set_cell_text(cell, text, link_part, rev=None):
    """One md cell -> the cell's first paragraph. Further paragraphs are removed;
    with a `rev` they are deleted as revisions (runs and paragraph marks), so
    accepting merges the cell into one paragraph and rejecting restores it."""
    paras = cell.paragraphs
    if rev is not None and norm_ws(_cell_plain(cell)) == norm_ws(md_plain(text)):
        return  # unchanged cell — leave as-is (multi-paragraph layout kept)
    if rev is None:
        for extra in paras[1:]:
            extra._p.getparent().remove(extra._p)
    else:
        for extra in paras[1:]:
            rev.delete_runs(extra._p)
        for merged in paras[:-1]:
            rev.mark_paragraph(merged._p, "w:del")
    set_paragraph_md(paras[0], text, link_part, rev=rev)


def sync_table(table, md_rows, link_part, rev=None):
    """Fill table from md rows. Grid-indexed: row.cells maps 1:1 to md cells
    (merged cells are written at every spanned position — same tc, same text).
    Extra rows copy the last row's layout with its content cleared; with a
    `rev` they are inserted rows, and rows the md dropped are deleted rows
    (kept in the table until the deletion is accepted)."""
    nrows = len(md_rows)
    rows = [row._tr for row in table.rows]
    for tr in rows[nrows:]:
        if rev is None:
            tr.getparent().remove(tr)
            continue
        for p in tr.iter(qn("w:p")):
            rev.delete_runs(p)
        rev.mark_row(tr, "w:del")
    while len(rows) < nrows:
        new = copy.deepcopy(rows[-1])
        for p in new.iter(qn("w:p")):
            for child in list(p):
                if child.tag != qn("w:pPr"):
                    p.remove(child)
        for trpr in new.findall(qn("w:trPr")):
            for mark in [*trpr.findall(qn("w:ins")), *trpr.findall(qn("w:del"))]:
                trpr.remove(mark)
        rows[-1].addnext(new)
        rows.append(new)
        if rev is not None:
            rev.mark_row(new, "w:ins")
    for r in range(nrows):
        cells = table.rows[r].cells
        for c in range(min(len(cells), len(md_rows[r]))):
            set_cell_text(cells[c], md_rows[r][c], link_part, rev=rev)


def insert_block(doc, body_elm, cursor, block, link_part, rev=None):
    """Insert an unanchored block after cursor; returns the new element.
    With a `rev`, the whole new block is an insertion: its runs, its paragraph
    marks and, for a table, every row."""
    if block["kind"] == "table":
        t = doc.add_table(
            rows=len(block["rows"]), cols=max((len(r) for r in block["rows"]), default=1)
        )
        if "Table Grid" in [s.name for s in doc.styles]:
            t.style = doc.styles["Table Grid"]
        tbl = t._tbl
        body_elm.remove(tbl)
        cursor.addnext(tbl)
        _fill_new_table(t, block["rows"], link_part, rev)
        return tbl
    if block["kind"] == "image":
        return _insert_images(doc, body_elm, cursor, block["paths"], rev)
    # paragraph-like
    style = f"Heading {block.get('level', 1)}" if block["kind"] == "heading" else None
    p = doc.add_paragraph("", style=style) if style else doc.add_paragraph()
    body_elm.remove(p._p)
    cursor.addnext(p._p)
    if style is None:
        _inherit_paragraph_properties(p._p, cursor)
    if rev is not None:
        rev.mark_paragraph(p._p, "w:ins")
    for text_i, fmt in inline_spans(block.get("text", "")):
        new_run(p, text_i, fmt, link_part, rev)
    return p._p


def _inherit_paragraph_properties(p_elm, previous):
    """A new paragraph continues the block before it: style, numbering, indentation and
    spacing are copied from its w:pPr (without that paragraph's revision marks or section
    break), so a reference added after a numbered reference stays numbered."""
    if previous.tag != qn("w:p") or previous.find(qn("w:pPr")) is None:
        return
    ppr = copy.deepcopy(previous.find(qn("w:pPr")))
    for tag in ("w:rPr", "w:sectPr", "w:pPrChange"):
        for e in ppr.findall(qn(tag)):
            ppr.remove(e)
    old = p_elm.find(qn("w:pPr"))
    if old is not None:
        p_elm.remove(old)
    p_elm.insert(0, ppr)


def _fill_new_table(table, md_rows, link_part, rev):
    """A new table has nothing to delete: write each cell as an insertion and
    mark every row and paragraph mark inserted."""
    for r, row in enumerate(table.rows):
        if rev is not None:
            rev.mark_row(row._tr, "w:ins")
        for c, cell in enumerate(row.cells):
            p = cell.paragraphs[0]
            if rev is not None:
                rev.mark_paragraph(p._p, "w:ins")
            text = md_rows[r][c] if c < len(md_rows[r]) else ""
            for text_i, fmt in inline_spans(text):
                new_run(p, text_i, fmt, link_part, rev)


def _insert_images(doc, body_elm, cursor, paths, rev):
    """Centred paragraph holding the pictures, scaled to share text width."""
    sec = doc.sections[-1]
    width = int((sec.page_width - sec.left_margin - sec.right_margin) * 0.95 / len(paths))
    p = doc.add_paragraph()
    p.alignment = 1  # centre
    body_elm.remove(p._p)
    cursor.addnext(p._p)
    for n, path in enumerate(paths, 1):
        if not os.path.isfile(path):
            raise UsageError(
                f"image not found: {path}", remedy="fix the image path or create the file"
            )
        run = p.add_run()
        run.add_picture(path, width=width)
        if n < len(paths):
            run.add_text(" ")
        if rev is not None:
            ins = rev.mark(p._p, "w:ins")
            run._r.addprevious(ins)
            ins.append(run._r)
    if rev is not None:
        rev.mark_paragraph(p._p, "w:ins")
    return p._p
