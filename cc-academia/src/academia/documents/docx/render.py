"""markdown → docx patch-back renderer.

Reads a `academia-docx extract` transcript (.md), walks the ORIGINAL template .docx
(which still carries the `ccxN` bookmarks), and patches each anchored block
with the md's content. Original layout and styles survive; unanchored
(new) blocks are inserted after the previous anchored block.

Usage:  academia-docx render <input.md> <template.docx> [output.docx] [--author NAME] [--no-track-changes]

Review mode is the default: a changed block keeps its old text as a deletion
(w:del) beside the new text as an insertion (w:ins), both stamped with the
`Revision` author and time, so the user can accept or reject each side in
Word's Review pane. Inserted paragraphs and table rows, and deleted ones,
are revisions too. Blocks whose md content equals the template's current
text are left untouched (no revision). A `revision` of None writes a clean
copy — only when the user explicitly asks for one.
"""

import copy
import datetime
import itertools
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

ANCHOR_PREFIX = "ccx"
ANCHOR_ONLY = re.compile(r"^<!--\s*(ccx\d+)\s*-->$")
HEADING_LINE = re.compile(r"^(#{1,6})\s*(?:<!--\s*(ccx\d+)\s*-->)?\s*(.*)$")
LIST_LINE = re.compile(r"^\s*(?:[-*]|\d+\.)\s+(?:<!--\s*(ccx\d+)\s*-->)?\s*(.*)$")
HEADER_LINE = re.compile(r"^>\s*\*\*(HEADER|FOOTER)\*\*\s*(?:<!--\s*(ccx\d+)\s*-->)?\s*(.*)$")
# A line made only of `![alt](path)` images → one centred picture paragraph;
# several images on one line share the text width side by side.
IMAGE_TOKEN = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)\)")
IMAGE_LINE = re.compile(r"^\s*(?:!\[[^\]]*\]\([^)\s]+\)\s*)+$")


@dataclass
class Revision:
    """Who and when every tracked change of one render is attributed to.

    Ids are drawn from one counter per render; `render` starts it above every
    `w:id` already in the document, so revision ids never collide.
    """

    author: str
    when: datetime.datetime
    _ids: itertools.count = field(default_factory=lambda: itertools.count(1), repr=False)

    @classmethod
    def now(cls, author: str) -> "Revision":
        return cls(author, datetime.datetime.now(datetime.UTC).replace(microsecond=0))

    @property
    def date(self) -> str:
        return self.when.astimezone(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    def start_ids_after(self, highest: int) -> None:
        self._ids = itertools.count(highest + 1)

    def mark(self, parent, tag):
        """A new `w:ins` / `w:del` element carrying this revision's id, author and date."""
        return parent.makeelement(
            qn(tag),
            {
                qn("w:id"): str(next(self._ids)),
                qn("w:author"): self.author,
                qn("w:date"): self.date,
            },
        )

    def mark_paragraph(self, p_elm, tag):
        """Mark a paragraph's mark inserted or deleted (w:pPr/w:rPr/w:ins|w:del)."""
        ppr = p_elm.find(qn("w:pPr"))
        if ppr is None:
            ppr = p_elm.makeelement(qn("w:pPr"), {})
            p_elm.insert(0, ppr)
        rpr = ppr.find(qn("w:rPr"))
        if rpr is None:
            rpr = ppr.makeelement(qn("w:rPr"), {})
            ppr.append(rpr)
        rpr.append(self.mark(rpr, tag))

    def mark_row(self, tr, tag):
        """Mark a table row inserted or deleted (w:trPr/w:ins|w:del)."""
        trpr = tr.find(qn("w:trPr"))
        if trpr is None:
            trpr = tr.makeelement(qn("w:trPr"), {})
            tbl_pr_ex = tr.find(qn("w:tblPrEx"))
            if tbl_pr_ex is not None:
                tbl_pr_ex.addnext(trpr)
            else:
                tr.insert(0, trpr)
        trpr.append(self.mark(trpr, tag))

    def delete_runs(self, parent):
        """Turn the runs directly under `parent` (a paragraph, hyperlink or insertion) into
        deletions: each run is wrapped in w:del and its w:t / w:instrText become w:delText /
        w:delInstrText. Existing deletions are left as they are."""
        for child in list(parent):
            if child.tag == qn("w:r"):
                for t in child.findall(qn("w:t")):
                    t.tag = qn("w:delText")
                for t in child.findall(qn("w:instrText")):
                    t.tag = qn("w:delInstrText")
                d = self.mark(parent, "w:del")
                child.addprevious(d)
                d.append(child)
            elif child.tag in (qn("w:hyperlink"), qn("w:ins"), qn("w:smartTag")):
                self.delete_runs(child)


def _highest_id(doc):
    """The highest numeric w:id in the body, headers and footers."""
    roots = [doc.element.body] + [c._element for s in doc.sections for c in (s.header, s.footer)]
    ids = [
        int(v)
        for root in roots
        for e in root.iter()
        if (v := e.get(qn("w:id"))) is not None and v.isdigit()
    ]
    return max(ids, default=0)


def enable_track_revisions(doc):
    """Ensure Word opens the output with revision tracking enabled."""
    settings = doc.settings.element
    if settings.find(qn("w:trackRevisions")) is None:
        settings.append(OxmlElement("w:trackRevisions"))


# ------------------------------------------------------------ inline markdown

TOKEN_RE = re.compile(r"(\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`|\[[^\]]*\]\([^)]*\)|[^*`]+)")
# `==text==` yellow highlight — split BEFORE the plain tokeniser, whose
# greedy catch-all would otherwise swallow it mid-text.
HL_RE = re.compile(r"==(.*?)==")


def parse_inline(text):
    """→ [(text, fmt)] with fmt in '', 'b', 'i', 'code', 'hl', 'hl+b',
    'hl+i', 'hl+code', or ('link', url). `==text==` renders as yellow
    highlight in Word; `==**text**==` combines highlight + bold."""
    tokens = []
    pos = 0
    for m in HL_RE.finditer(text):
        if m.start() > pos:
            _parse_inline_plain(text[pos : m.start()], tokens)
        inner = m.group(1)
        sub = parse_inline(inner)
        if len(sub) == 1 and sub[0][1] in ("b", "i", "code"):
            tokens.append((sub[0][0], "hl+" + sub[0][1]))
        else:
            tokens.append((inner, "hl"))
        pos = m.end()
    if pos < len(text):
        _parse_inline_plain(text[pos:], tokens)
    return tokens


def _parse_inline_plain(text, tokens):
    for m in TOKEN_RE.finditer(text):
        tok = m.group(0)
        if tok.startswith("**") and tok.endswith("**") and len(tok) > 4:
            tokens.append((tok[2:-2], "b"))
        elif tok.startswith("*") and tok.endswith("*") and len(tok) > 2:
            tokens.append((tok[1:-1], "i"))
        elif tok.startswith("`") and tok.endswith("`"):
            tokens.append((tok[1:-1], "code"))
        else:
            link = re.match(r"\[([^\]]*)\]\(([^)]*)\)", tok)
            if link and link.group(0) == tok:
                tokens.append((link.group(1), ("link", link.group(2))))
            else:
                tokens.append((tok, ""))


def _make_element(elm, tag, attrs=None):
    e = elm.makeelement(qn(tag), attrs or {})
    return e


def _new_run(paragraph, text, fmt, link_part, rev):
    """Append one run. A `rev` wraps the run in a w:ins revision. w:t keeps leading/trailing
    spaces with xml:space="preserve" — without it Word silently drops
    run-boundary spaces (e.g. 'adding ==GBP 200,000== by' → 'addingGBP…by')."""
    elm = paragraph._p
    holder = elm
    if rev is not None:
        ins = rev.mark(elm, "w:ins")
        elm.append(ins)
        holder = ins
    if isinstance(fmt, tuple) and fmt[0] == "link":
        url = fmt[1]
        rel = link_part.relate_to(url, RT.HYPERLINK, is_external=True)
        link = _make_element(elm, "w:hyperlink", {qn("r:id"): rel.rId})
        run = _make_element(elm, "w:r")
        link.append(run)
        holder.append(link)
    else:
        run = _make_element(elm, "w:r")
        holder.append(run)
    hl = fmt in ("hl", "hl+b", "hl+i", "hl+code")
    sub = fmt[3:] if hl else fmt
    if hl or sub in ("b", "i", "code"):
        rpr = _make_element(elm, "w:rPr")
        if hl:
            rpr.append(_make_element(elm, "w:highlight", {qn("w:val"): "yellow"}))
        if sub == "b":
            rpr.append(_make_element(elm, "w:b"))
        elif sub == "i":
            rpr.append(_make_element(elm, "w:i"))
        elif sub == "code":
            rpr.append(
                _make_element(
                    elm, "w:rFonts", {qn("w:ascii"): "Consolas", qn("w:hAnsi"): "Consolas"}
                )
            )
        run.append(rpr)
    t = _make_element(elm, "w:t")
    t.text = text
    if text != text.strip():
        t.set(qn("xml:space"), "preserve")
    run.append(t)


def _plain_text(elm):
    """Concatenated text of all w:t under elm (template current content)."""
    return "".join(t.text or "" for t in elm.iter(qn("w:t")))


def _md_plain(text):
    """Strip inline markdown markers from an md block's text so it can be
    compared with the template's plain text. Without this, every block whose
    md carries `**bold**`/`==highlight==`/link markers looks "changed" and
    gets rewritten (and revision-marked) even though the text is identical."""
    return "".join(t for t, _ in parse_inline(text))


def _norm_ws(s):
    """Normalise whitespace and curly quotes so unchanged template text
    isn't misjudged as changed. The docx carries double spaces, NBSP and
    curly quotes (' ' " ") that the md copy writes as single spaces and
    straight quotes; without this, untouched template lines (e.g. "time.
    We have already added..." or "Associate's holidays") get revision-
    marked even though nothing changed."""
    s = re.sub(r"\s+", " ", s).strip()
    return s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')


def _has_bold(elm):
    return any(
        r.find(qn("w:rPr")) is not None and r.find(qn("w:rPr")).find(qn("w:b")) is not None
        for r in elm.iter(qn("w:r"))
    )


def _unchanged(template_elm, md_text):
    """Same plain text (whitespace/quote-normalised) AND no formatting the
    md adds that the template text doesn't carry. The second clause keeps
    answer marks like "Select one: Yes / **No**" — same text, but the bold
    is an intentional change — while template headings (already bold in the
    docx) and untouched instruction lines stay pristine."""
    if _norm_ws(_plain_text(template_elm)) != _norm_ws(_md_plain(md_text)):
        return False
    return not ("**" in md_text and not _has_bold(template_elm))


def set_paragraph_md(p, text, link_part, rev=None):
    """Replace a paragraph's runs with parsed inline markdown.
    Keeps w:pPr and any ccx bookmark pair (the round-trip anchors).
    With a `rev`, blocks whose content is unchanged are left untouched (no
    revision); a changed block keeps its old runs as w:del and gains the new
    ones as w:ins. Without one, the old runs are simply replaced."""
    elm = p._p
    if rev is not None and _unchanged(elm, text):
        return  # unchanged — template text stays pristine, no revision
    if rev is not None:
        rev.delete_runs(elm)
    else:
        for child in list(elm):
            if child.tag in (qn("w:pPr"), qn("w:bookmarkStart"), qn("w:bookmarkEnd")):
                continue
            elm.remove(child)
    for text_i, fmt in parse_inline(text):
        _new_run(p, text_i, fmt, link_part, rev)


def _cell_plain(cell):
    """All paragraphs of a cell joined — a template cell can hold one
    sentence split across several paragraphs (e.g. the T&D description),
    so comparing only paras[0] would misjudge it as changed."""
    return " ".join(_plain_text(p._p) for p in cell.paragraphs)


def set_cell_text(cell, text, link_part, rev=None):
    """One md cell -> the cell's first paragraph. Further paragraphs are removed;
    with a `rev` they are deleted as revisions (runs and paragraph marks), so
    accepting merges the cell into one paragraph and rejecting restores it."""
    paras = cell.paragraphs
    if rev is not None and _norm_ws(_cell_plain(cell)) == _norm_ws(_md_plain(text)):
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


# -------------------------------------------------------------- md parsing


def _parse_table(lines):
    rows = []
    for line in lines:
        cells = [c.strip().replace(r"\|", "|") for c in line.strip().strip("|").split("|")]
        # separator row = every cell is dashes; empty cells are DATA, not separators
        if cells and all(c and re.fullmatch(r":?-{3,}:?", c) for c in cells):
            continue
        rows.append(cells)
    return rows


PARA_ANCHOR = re.compile(r"^<!--\s*(ccx\d+)\s*-->\s*(.*)$")
PLAIN_COMMENT = re.compile(r"^<!--.*-->$")


def _parse_md_full(text):
    """→ list of block dicts:
    {kind: 'empty'|'para'|'heading'|'list'|'header'|'table',
     anchor: id|None, text?, level?, rows?}
    Tables are consumed contiguously (index-based loop)."""
    lines = text.splitlines()
    blocks = []
    pending = None
    i = 0
    while i < len(lines):
        raw = lines[i]
        line = raw.rstrip()
        m = ANCHOR_ONLY.match(line)
        if m:
            pending = m.group(1)
            i += 1
            continue
        if not line.strip():
            if pending:
                blocks.append({"kind": "empty", "anchor": pending})
                pending = None
            i += 1
            continue
        if line.lstrip().startswith("|"):
            tbl = [line]
            i += 1
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                tbl.append(lines[i].rstrip())
                i += 1
            blocks.append({"kind": "table", "anchor": pending, "rows": _parse_table(tbl)})
            pending = None
            continue
        m = HEADER_LINE.match(line)
        if m:
            blocks.append({"kind": "header", "anchor": m.group(2), "text": m.group(3)})
            i += 1
            continue
        m = HEADING_LINE.match(line)
        if m:
            blocks.append(
                {
                    "kind": "heading",
                    "anchor": m.group(2),
                    "level": len(m.group(1)),
                    "text": m.group(3),
                }
            )
            i += 1
            continue
        m = LIST_LINE.match(line)
        if m:
            blocks.append({"kind": "list", "anchor": m.group(1), "text": m.group(2)})
            i += 1
            continue
        if not pending and IMAGE_LINE.match(line):
            blocks.append(
                {
                    "kind": "image",
                    "anchor": None,
                    "paths": [m.group(2) for m in IMAGE_TOKEN.finditer(line)],
                }
            )
            i += 1
            continue
        m = PARA_ANCHOR.match(line)  # extraction format: <!-- ccxN --> text
        if m:
            blocks.append({"kind": "para", "anchor": m.group(1), "text": m.group(2)})
            i += 1
            continue
        if PLAIN_COMMENT.match(line):
            i += 1  # metadata comment (e.g. transcript header) — skip
            continue
        blocks.append({"kind": "para", "anchor": pending, "text": line})
        pending = None
        i += 1
    if pending:
        blocks.append({"kind": "empty", "anchor": pending})
    return blocks


# ---------------------------------------------------------------- anchors


def _block_anchors(root, anchors):
    """Find ccxN bookmarkStart elements under `root`; record target block."""
    for bm in root.iter(qn("w:bookmarkStart")):
        name = bm.get(qn("w:name") or "")
        if not name.startswith(ANCHOR_PREFIX):
            continue
        parent = bm.getparent()
        if parent.tag == qn("w:p"):
            anchors[name] = ("p", parent)
        else:
            nxt = bm.getnext()
            if nxt is not None and nxt.tag in (qn("w:p"), qn("w:tbl")):
                anchors[name] = (nxt.tag.rsplit("}", 1)[-1], nxt)


def build_anchor_map(doc):
    anchors = {}
    _block_anchors(doc.element.body, anchors)
    for section in doc.sections:
        for container in (section.header, section.footer):
            _block_anchors(container._element, anchors)
    return anchors


# ------------------------------------------------------------- table sync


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


# --------------------------------------------------------------- insert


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
    if rev is not None:
        rev.mark_paragraph(p._p, "w:ins")
    for text_i, fmt in parse_inline(block.get("text", "")):
        _new_run(p, text_i, fmt, link_part, rev)
    return p._p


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
            for text_i, fmt in parse_inline(text):
                _new_run(p, text_i, fmt, link_part, rev)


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
            raise FileNotFoundError(f"image not found: {path}")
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


# ----------------------------------------------------------------- main


def default_output_path(md_path, docx_path, today=None):
    """Return a traceable output path inside the transcript's project."""
    stem = os.path.splitext(os.path.basename(os.fspath(docx_path)))[0]
    date = (today or datetime.date.today()).strftime("%y%m%d")
    project_dir = os.path.dirname(os.path.abspath(os.fspath(md_path)))
    return Path(project_dir) / "out" / f"{stem}-{date}.docx"


def render(md_path, docx_path, out_path, revision):
    """Patch `md_path` into a copy of `docx_path` at `out_path`. `revision` (a
    `Revision`) writes every change as a tracked change; None writes a clean copy."""
    template_path = os.path.normcase(os.path.abspath(docx_path))
    output_path = os.path.normcase(os.path.abspath(out_path))
    same_file = template_path == output_path
    if not same_file and os.path.exists(out_path):
        same_file = os.path.samefile(docx_path, out_path)
    if same_file:
        raise ValueError("output path must not overwrite the template docx")

    with open(md_path, encoding="utf-8") as f:
        md_text = f.read()
    doc = Document(docx_path)
    rev = revision
    if rev is not None:
        enable_track_revisions(doc)
        rev.start_ids_after(_highest_id(doc))
    body_elm = doc.element.body
    anchors = build_anchor_map(doc)
    link_part = doc.part

    blocks = _parse_md_full(md_text)
    md_dir = os.path.dirname(os.path.abspath(md_path))
    for block in blocks:  # image paths are relative to the md file
        if block["kind"] == "image":
            block["paths"] = [os.path.join(md_dir, p) for p in block["paths"]]
    anchor_errors = []
    for block in blocks:
        anchor = block["anchor"]
        if not anchor:
            continue
        entry = anchors.get(anchor)
        if entry is None:
            anchor_errors.append(f"{anchor}: not found in template")
            continue
        actual_kind = entry[0]
        expected_kind = "tbl" if block["kind"] == "table" else "p"
        if actual_kind != expected_kind:
            anchor_errors.append(
                f"{anchor}: markdown expects {expected_kind}, template contains {actual_kind}"
            )
    if anchor_errors:
        raise ValueError("invalid markdown anchors: " + "; ".join(anchor_errors))

    cursor = None
    for block in blocks:
        if block["anchor"]:
            entry = anchors.get(block["anchor"])
            kind, elm = entry
            if kind == "p" and block["kind"] != "table":
                p = Paragraph(elm, doc)
                set_paragraph_md(p, block.get("text", ""), link_part, rev=rev)
            elif kind == "tbl" and block["kind"] == "table":
                sync_table(Table(elm, doc), block["rows"], link_part, rev=rev)
            if elm.getparent() is body_elm:  # only body blocks position inserts
                cursor = elm
        else:
            if cursor is None:
                cursor = body_elm[0]
            cursor = insert_block(doc, body_elm, cursor, block, link_part, rev=rev)

    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    doc.save(out_path)
    return out_path
