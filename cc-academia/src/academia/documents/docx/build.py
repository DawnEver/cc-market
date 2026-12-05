"""Generic structured-content -> Word docx builder.

Reads a content data file (TOML, never executed) and renders it as a clean Word document
with a 4-level nested-bullet hierarchy (distinct glyphs per level), and -- when a
baseline document is given -- a colour-coded review of changes against that baseline.

Content file format (TOML):
    title = "Document title"
    kept_headings = ["Personnel"]   # optional: headings never flagged as changed
    [[items]]
    kind = "l1"                     # l1|l2|l3|l4|p take `text`; table takes `rows`
    text = "..."
    [[items]]
    kind = "table"
    rows = [["head", "head"], ["cell", "cell"]]

Usage:
    academia docx build <content.toml> <out_dir> [--baseline <baseline.docx>] [--name <stem>]
Outputs (in <out_dir>):
    <name>.docx            clean document
    <name>_review.docx     colour-coded review vs <baseline>  (only with --baseline)

The baseline-relative review classifies each content item against the baseline document by
fuzzy text matching: similarity above ``kept_above`` -> KEPT, above ``edited_above`` -> EDITED,
otherwise NEW.
"""

from __future__ import annotations

import difflib
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.shared import Pt

from academia.core import text as core_text
from academia.core.errors import UsageError
from academia.documents.ooxml import qn

# --- tunable presentation -------------------------------------------------
BULLET_LEVEL = {"l1": 0, "l2": 1, "l3": 2, "l4": 3}
KINDS = (*BULLET_LEVEL, "p", "table")
GLYPHS = ["\u2022", "\u2013", "\u25aa", "\u00b7"]  # bullet, en dash, small square, middle dot
INDENTS = [540, 900, 1260, 1620]  # twips per level
FILL = {"new": "E2EFDA", "edited": "FFF2CC", "kept": None}
LABEL = {"new": "NEW", "edited": "EDITED", "kept": "KEPT"}
#: Default similarity thresholds of the baseline review (difflib ratio on normalised text).
KEPT_ABOVE = 0.82
EDITED_ABOVE = 0.45


@dataclass(frozen=True)
class Item:
    """One content item: a bullet (l1-l4) or paragraph (p) with `text`, or a table with `rows`."""

    kind: str
    text: str = ""
    rows: tuple[tuple[str, ...], ...] = ()


@dataclass(frozen=True)
class Content:
    title: str
    items: tuple[Item, ...]
    kept_headings: tuple[str, ...] = ()


def load_content(path: str | Path) -> Content:
    """Parse and validate a TOML content file; raises ValueError naming the first defect."""
    data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    unknown = set(data) - {"title", "kept_headings", "items"}
    if unknown:
        raise UsageError(
            f"{path}: unknown key(s) {sorted(unknown)}",
            remedy="keep only the keys title, kept_headings and items",
        )
    title = data.get("title")
    if not isinstance(title, str) or not title:
        raise UsageError(f"{path}: needs a string `title`", remedy="add a non-empty `title` string")
    kept = data.get("kept_headings", [])
    if not isinstance(kept, list) or not all(isinstance(h, str) for h in kept):
        raise UsageError(
            f"{path}: `kept_headings` must be a list of strings",
            remedy='write `kept_headings` as a list of heading strings, e.g. ["Introduction"]',
        )
    items = tuple(_item(path, n, raw) for n, raw in enumerate(data.get("items", []), 1))
    return Content(title, items, tuple(kept))


def _item(path, n: int, raw: dict) -> Item:
    where = f"{path}: item {n}"
    kind = raw.get("kind")
    if kind not in KINDS:
        raise UsageError(
            f"{where}: unknown kind {kind!r}", remedy=f"set `kind` to one of {', '.join(KINDS)}"
        )
    field = "rows" if kind == "table" else "text"
    extra = set(raw) - {"kind", field}
    if extra:
        raise UsageError(
            f"{where}: unknown key(s) {sorted(extra)} for kind {kind!r}",
            remedy=f"a {kind!r} item takes only `kind` and `{field}`",
        )
    if kind == "table":
        rows = raw.get("rows")
        if not rows or not all(isinstance(r, list) and r for r in rows):
            raise UsageError(
                f"{where}: table has no rows or an empty row",
                remedy="give `rows` as a non-empty list of non-empty lists of cells",
            )
        if len({len(r) for r in rows}) != 1:
            raise UsageError(
                f"{where}: table rows differ in length",
                remedy='give every row the same number of cells (use "" for a blank cell)',
            )
        return Item(kind, rows=tuple(tuple(str(c) for c in r) for r in rows))
    text = raw.get("text")
    if not isinstance(text, str) or not text:
        raise UsageError(
            f"{where}: kind {kind!r} has no text", remedy="add a non-empty `text` string"
        )
    return Item(kind, text=text)


# --------------------------------------------------------------------------
# numbering (4-level bullets with distinct glyphs)
# --------------------------------------------------------------------------
def setup_numbering(doc):
    num_part = doc.part.numbering_part.element
    abstractNum = OxmlElement("w:abstractNum")
    abstractNum.set(qn("w:abstractNumId"), "100")
    for level in range(4):
        lvl = OxmlElement("w:lvl")
        lvl.set(qn("w:ilvl"), str(level))
        start = OxmlElement("w:start")
        start.set(qn("w:val"), "1")
        numFmt = OxmlElement("w:numFmt")
        numFmt.set(qn("w:val"), "bullet")
        lvlText = OxmlElement("w:lvlText")
        lvlText.set(qn("w:val"), GLYPHS[level])
        rPr = OxmlElement("w:rPr")
        rFonts = OxmlElement("w:rFonts")
        rFonts.set(qn("w:ascii"), "Calibri")
        rFonts.set(qn("w:hAnsi"), "Calibri")
        rPr.append(rFonts)
        pPr = OxmlElement("w:pPr")
        ind = OxmlElement("w:ind")
        ind.set(qn("w:left"), str(INDENTS[level]))
        ind.set(qn("w:hanging"), "360")
        pPr.append(ind)
        for el in (start, numFmt, lvlText, rPr, pPr):
            lvl.append(el)
        abstractNum.append(lvl)
    num_part.append(abstractNum)
    num = OxmlElement("w:num")
    num.set(qn("w:numId"), "100")
    abId = OxmlElement("w:abstractNumId")
    abId.set(qn("w:val"), "100")
    num.append(abId)
    num_part.append(num)


def new_document():
    doc = Document()
    n = doc.styles["Normal"]
    n.font.name = "Calibri"
    n.font.size = Pt(11)
    n.paragraph_format.space_after = Pt(4)
    setup_numbering(doc)
    return doc


def shade(p, fill):
    if not fill:
        return
    pPr = p._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    pPr.append(shd)


def shade_cell(cell, fill):
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    tcPr.append(shd)


def add_par(doc, text, bold=False, centered=False, size=None):
    p = doc.add_paragraph()
    r = p.add_run(text)
    r.font.bold = bold
    if size:
        r.font.size = size
    if centered:
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    return p


def add_bullet(doc, text, level, bold=False):
    p = doc.add_paragraph()
    pPr = p._p.get_or_add_pPr()
    numPr = OxmlElement("w:numPr")
    ilvl = OxmlElement("w:ilvl")
    ilvl.set(qn("w:val"), str(level))
    numId = OxmlElement("w:numId")
    numId.set(qn("w:val"), "100")
    numPr.append(ilvl)
    numPr.append(numId)
    pPr.insert(0, numPr)
    r = p.add_run(text)
    r.font.bold = bold
    return p


# --------------------------------------------------------------------------
# content rendering
# --------------------------------------------------------------------------
def render_item(doc, item: Item):
    """Add one content item to `doc`. Returns the added paragraph (None for a table)."""
    if item.kind == "table":
        t = doc.add_table(rows=len(item.rows), cols=len(item.rows[0]))
        t.style = "Table Grid"
        for i, row in enumerate(item.rows):
            for j, cell in enumerate(row):
                c = t.cell(i, j)
                c.text = ""
                r = c.paragraphs[0].add_run(cell)
                r.font.size = Pt(10)
                if i == 0:
                    r.font.bold = True
        return None
    if item.kind == "p":
        return add_par(doc, item.text)
    return add_bullet(doc, item.text, BULLET_LEVEL[item.kind], bold=item.kind in ("l1", "l2"))


def build_clean(content: Content):
    doc = new_document()
    add_par(doc, content.title, bold=True, centered=True, size=Pt(16))
    for item in content.items:
        render_item(doc, item)
    return doc


# --------------------------------------------------------------------------
# baseline-relative review
# --------------------------------------------------------------------------
def load_baseline_texts(path):
    texts = (
        "".join(x.text or "" for x in p._p.iter(qn("w:t"))).strip()
        for p in Document(path).paragraphs
    )
    return [t for t in texts if t]


def similarity_text(t):
    """Lower-case alphanumeric words only: what the baseline similarity ratio compares."""
    return re.sub(r"[^a-z0-9]+", " ", t.lower())


def classify_vs_baseline(item: Item, baseline_texts, kept_headings, kept_above, edited_above):
    """Change type of one text item against a baseline: "kept", "edited" or "new"."""
    if item.kind in BULLET_LEVEL and item.text in kept_headings:
        return "kept"
    nv = similarity_text(item.text)
    best = max(
        (difflib.SequenceMatcher(None, nv, similarity_text(t)).ratio() for t in baseline_texts),
        default=0.0,
    )
    if best > kept_above:
        return "kept"
    if best > edited_above:
        return "edited"
    return "new"


DESCRIPTION = {"edited": "rewritten / updated vs baseline", "new": "new vs baseline"}


def _log_label(item: Item) -> str:
    if item.kind == "l1":
        return item.text
    if item.kind == "l4":
        return item.text[:42] + ("..." if len(item.text) > 42 else "")
    return item.text.split("[")[0].strip()[:42] if "[" in item.text else item.text[:42]


def build_review(
    content: Content,
    baseline_path,
    baseline_label="baseline",
    *,
    kept_above: float = KEPT_ABOVE,
    edited_above: float = EDITED_ABOVE,
):
    doc = new_document()
    baseline_texts = load_baseline_texts(baseline_path)
    changes = {
        id(item): classify_vs_baseline(
            item, baseline_texts, content.kept_headings, kept_above, edited_above
        )
        for item in content.items
        if item.kind != "table"
    }

    add_par(doc, f"REVIEW \u2014 changes vs {baseline_label}", bold=True, size=Pt(14))
    add_par(doc, "Body colour-coded by change type:")
    for lab, fill, meaning in [
        ("NEW", FILL["new"], "not present in baseline"),
        ("EDITED", FILL["edited"], "rewritten / updated from baseline"),
        ("KEPT", None, "unchanged from baseline"),
    ]:
        p = doc.add_paragraph()
        p.add_run(f"\u25a0 {lab}  = {meaning}")
        if fill:
            shade(p, fill)
    add_par(doc, "")
    add_par(doc, "Change log:", bold=True)

    log_rows = [["#", "Type", "Item", "What changed"]]
    for item in content.items:
        c = changes.get(id(item), "kept")
        if c != "kept":
            log_rows.append([str(len(log_rows)), LABEL[c], _log_label(item), DESCRIPTION[c]])
    t = doc.add_table(rows=len(log_rows), cols=4)
    t.style = "Table Grid"
    for i, row in enumerate(log_rows):
        for j, cell in enumerate(row):
            c = t.cell(i, j)
            c.text = ""
            r = c.paragraphs[0].add_run(cell)
            r.font.size = Pt(8.5)
            if i == 0:
                r.font.bold = True
            else:
                shade_cell(c, FILL[row[1].lower()])
    doc.add_page_break()

    add_par(doc, content.title, bold=True, centered=True, size=Pt(16))
    for item in content.items:
        p = render_item(doc, item)
        if p is not None:
            shade(p, FILL[changes[id(item)]])
    return doc


# --------------------------------------------------------------------------
def word_count(content: Content):
    """Words of the title, items and table cells (core.text.word_count)."""
    joined = [content.title]
    for item in content.items:
        joined += [" ".join(r) for r in item.rows] if item.kind == "table" else [item.text]
    return core_text.word_count(" ".join(joined))
