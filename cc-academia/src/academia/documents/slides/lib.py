"""Shared primitives: shape classification, reading order, slot discovery, text/table filling,
relationship-aware shape copying. Pure python-pptx + lxml; no PowerPoint needed."""

import copy
import re
import tomllib

from lxml import etree
from pptx.enum.shapes import MSO_SHAPE_TYPE, PP_PLACEHOLDER
from pptx.opc.constants import RELATIONSHIP_TYPE as RT

from academia.core.errors import UsageError
from academia.documents import omml
from academia.documents.ooxml import NS, qn

EMU_PER_INCH = 914400
TITLE_TYPES = {PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE, PP_PLACEHOLDER.VERTICAL_TITLE}
FOOTER_TYPES = {PP_PLACEHOLDER.SLIDE_NUMBER, PP_PLACEHOLDER.FOOTER, PP_PLACEHOLDER.DATE}
R_NS = qn("r:")
BR = "<br>"  # in text: a line break (a:br) inside a paragraph


def load_toml(path):
    with open(path, "rb") as f:
        return tomllib.load(f)


def inches(emu):
    return round((emu or 0) / EMU_PER_INCH, 2)


# --- classification -------------------------------------------------------


def placeholder_type(shape):
    return shape.placeholder_format.type if shape.is_placeholder else None


def classify(shape, static_names=()):
    """Return one of: title, footer, picture, table, text, static."""
    if shape.name in static_names:
        return "static"
    ph = placeholder_type(shape)
    if ph in TITLE_TYPES:
        return "title"
    if ph in FOOTER_TYPES:
        return "footer"
    if shape.shape_type == MSO_SHAPE_TYPE.PICTURE or ph == PP_PLACEHOLDER.PICTURE:
        return "picture"
    if getattr(shape, "has_table", False) and shape.has_table:
        return "table"
    if (
        shape.shape_type != MSO_SHAPE_TYPE.GROUP
        and shape.has_text_frame
        and shape.text_frame.text.strip()
    ):
        return "text"
    return "static"


SLOT_PREFIX = {"picture": "image", "text": "text", "table": "table"}


def reading_order(shapes):
    """Rows top→bottom (a shape joins a row when its top is within half a height of the row's
    first shape), then left→right inside each row."""
    rows = []
    for s in sorted(shapes, key=lambda s: (s.top or 0, s.left or 0)):
        if rows:
            head = rows[-1][0]
            if (s.top or 0) - (head.top or 0) < 0.5 * min(head.height or 1, s.height or 1):
                rows[-1].append(s)
                continue
        rows.append([s])
    return [s for row in rows for s in sorted(row, key=lambda s: s.left or 0)]


def slot_map(slide, static_names=()):
    """{shape_id: slot label} for fillable shapes, e.g. {5: 'image[0]', 2: 'title'}."""
    labels, by_kind = {}, {}
    for shape in slide.shapes:
        kind = classify(shape, static_names)
        if kind == "title":
            labels[shape.shape_id] = "title"
        elif kind in SLOT_PREFIX:
            by_kind.setdefault(kind, []).append(shape)
    for kind, shapes in by_kind.items():
        for i, s in enumerate(reading_order(shapes)):
            labels[s.shape_id] = f"{SLOT_PREFIX[kind]}[{i}]"
    return labels


# --- copying --------------------------------------------------------------


def append_element(slide, el):
    slide.shapes._spTree.insert_element_before(el, "p:extLst")
    return el


def copy_shape(el, src_part, dst_slide):
    """Deep-copy a shape element onto dst_slide, re-pointing every relationship it uses
    (any r:* attribute — pictures, links, charts, SmartArt). Links to other slides are removed:
    the target may be dropped from the output, and a kept link would drag it back in."""
    new = copy.deepcopy(el)
    dst_part = dst_slide.part
    for node in list(new.iter()):
        for attr, rid in list(node.attrib.items()):
            if not attr.startswith(R_NS) or rid not in src_part.rels:
                continue
            rel = src_part.rels[rid]
            if rel.reltype == RT.SLIDE:
                if node.getparent() is not None:
                    node.getparent().remove(node)
                break
            if rel.is_external:
                new_rid = dst_part.relate_to(rel.target_ref, rel.reltype, is_external=True)
            else:
                new_rid = dst_part.relate_to(rel.target_part, rel.reltype)
            node.set(attr, new_rid)
    return append_element(dst_slide, new)


def renumber_shape_ids(slide):
    """Make shape ids unique; connector end-points follow their shapes."""
    tree = slide.shapes._spTree
    mapping = {}
    for i, node in enumerate(tree.iter(qn("p:cNvPr")), start=2):
        mapping.setdefault(node.get("id"), str(i))
        node.set("id", str(i))
    for cxn in tree.iter(qn("a:stCxn"), qn("a:endCxn")):
        if cxn.get("id") in mapping:
            cxn.set("id", mapping[cxn.get("id")])


# --- text -----------------------------------------------------------------

BOLD_RE = re.compile(r"\*\*(.+?)\*\*")


def split_bold(line):
    parts, pos = [], 0
    for m in BOLD_RE.finditer(line):
        if m.start() > pos:
            parts.append((line[pos : m.start()], False))
        parts.append((m.group(1), True))
        pos = m.end()
    if pos < len(line) or not parts:
        parts.append((line[pos:], False))
    return parts


def _as_rpr(el):
    if el is None:
        return etree.Element(qn("a:rPr"))
    rpr = etree.Element(qn("a:rPr"), attrib=dict(el.attrib))
    for child in el:
        rpr.append(copy.deepcopy(child))
    return rpr


JC = {"l": "left", "ctr": "center", "r": "right", "just": "left", "dist": "left"}


def set_text(tx_body, text):
    """Replace all paragraphs of an a:txBody / p:txBody with `text`, keeping the first paragraph's
    paragraph and run formatting. Two leading spaces per indent level; **bold** supported;
    `$...$` / whole-paragraph `$$...$$` become native equations (`equation`), `\\$` is a literal $."""
    paras = tx_body.findall(qn("a:p"))
    proto = paras[0] if paras else etree.Element(qn("a:p"))
    ppr = proto.find(qn("a:pPr"))
    first_run = proto.find(qn("a:r"))
    rpr = _as_rpr(
        first_run.find(qn("a:rPr")) if first_run is not None else proto.find(qn("a:endParaRPr"))
    )
    rpr.attrib.pop("b", None)
    for p in paras:
        tx_body.remove(p)
    for line in text.split("\n"):
        stripped = line.lstrip(" ")
        level = (len(line) - len(stripped)) // 2
        p = etree.SubElement(tx_body, qn("a:p"))
        if ppr is not None or level:
            new_ppr = copy.deepcopy(ppr) if ppr is not None else etree.Element(qn("a:pPr"))
            if level:
                new_ppr.set("lvl", str(level))
            else:
                new_ppr.attrib.pop("lvl", None)
            p.append(new_ppr)
        if not stripped:
            end = copy.deepcopy(rpr)
            end.tag = qn("a:endParaRPr")
            p.append(end)
            continue
        segments = split_bold(stripped)
        lone = len(segments) == 1 and omml.split_math(segments[0][0])
        if lone and len(lone) == 1 and lone[0][0] == "inline":
            # PowerPoint would centre an equation-only paragraph; keep the paragraph's alignment
            algn = new_ppr.get("algn", "l") if ppr is not None or level else "l"
            seg_rpr = copy.deepcopy(rpr)
            if segments[0][1]:
                seg_rpr.set("b", "1")
            p.append(equation(lone[0][1], seg_rpr, jc=JC.get(algn, "left")))
            continue
        for seg, bold in split_bold(stripped):
            seg_rpr = copy.deepcopy(rpr)
            if bold:
                seg_rpr.set("b", "1")
            for kind, span in omml.split_math(seg):
                if kind != "text":
                    p.append(equation(span, seg_rpr, display=kind == "display"))
                    continue
                for k, piece in enumerate(span.split(BR)):
                    if k:
                        etree.SubElement(p, qn("a:br")).append(copy.deepcopy(rpr))
                    if not piece:
                        continue
                    r = etree.SubElement(p, qn("a:r"))
                    r.append(copy.deepcopy(seg_rpr))
                    etree.SubElement(r, qn("a:t")).text = piece


def get_text(tx_body):
    """Inverse of set_text (indent levels and fully-bold runs)."""
    lines = []
    for p in tx_body.findall(qn("a:p")):
        ppr = p.find(qn("a:pPr"))
        level = int(ppr.get("lvl", "0")) if ppr is not None else 0
        chunks = []
        for r in p.iter(qn("a:r"), qn("a:fld"), qn("a:br")):
            if r.tag == qn("a:br"):
                chunks.append((BR, None))
                continue
            t = r.findtext(qn("a:t")) or ""
            if r.getparent().tag != qn("mc:Fallback"):
                t = t.replace("$", "\\$")  # an equation's fallback run already reads $LaTeX$
            rp = r.find(qn("a:rPr"))
            chunks.append((t, rp is not None and rp.get("b") in ("1", "true")))
        merged = []
        for t, b in chunks:  # merge adjacent runs with equal boldness
            if merged and b is None:  # a break joins whichever run precedes it
                merged[-1] = (merged[-1][0] + t, merged[-1][1])
            elif merged and merged[-1][1] == b:
                merged[-1] = (merged[-1][0] + t, b)
            else:
                merged.append((t, b))
        body = "".join(f"**{t}**" if b and t.strip() else t for t, b in merged)
        lines.append("  " * level + body if body else "")
    return "\n".join(lines)


def shape_tx_body(el):
    return el.find(qn("p:txBody"))


# --- tables ---------------------------------------------------------------


def table_rows(graphic_frame_el):
    return graphic_frame_el.findall(".//" + qn("a:tr"))


def get_table(graphic_frame_el):
    return [
        [get_text(tc.find(qn("a:txBody"))) for tc in tr.findall(qn("a:tc"))]
        for tr in table_rows(graphic_frame_el)
    ]


def set_table_columns(graphic_frame_el, ncols, width_emu):
    """Re-grid a table to `ncols` equal columns over `width_emu`: extra columns copy the last cell of each row
    (its style), surplus columns are removed. The one place a table's column count changes."""
    if ncols < 1:
        raise UsageError("table has no columns", remedy="give the table at least one column")
    grid = graphic_frame_el.find(".//" + qn("a:tblGrid"))
    cols = grid.findall(qn("a:gridCol"))
    for tr in table_rows(graphic_frame_el):
        tcs = tr.findall(qn("a:tc"))
        while len(tcs) < ncols:
            new = copy.deepcopy(tcs[-1])
            tcs[-1].addnext(new)
            tcs.append(new)
        for tc in tcs[ncols:]:
            tr.remove(tc)
    while len(cols) < ncols:
        new = copy.deepcopy(cols[-1])
        cols[-1].addnext(new)
        cols.append(new)
    for col in cols[ncols:]:
        grid.remove(col)
    for col in grid.findall(qn("a:gridCol")):
        col.set("w", str(int(width_emu) // ncols))


def set_table(graphic_frame_el, rows):
    """Fill a table; row count follows `rows` (extra rows deep-copy the last row), columns are fixed."""
    trs = table_rows(graphic_frame_el)
    if not rows:
        raise UsageError(
            "table has no rows (template content would otherwise remain)",
            remedy="give the table at least one row",
        )
    if not trs:
        raise UsageError(
            "template table has no rows", remedy="use a template table with at least one row"
        )
    ncols = len(trs[0].findall(qn("a:tc")))
    while len(trs) < len(rows):
        new = copy.deepcopy(trs[-1])
        trs[-1].addnext(new)
        trs.append(new)
    while len(trs) > len(rows) and len(trs) > 1:
        tr = trs.pop()
        tr.getparent().remove(tr)
    for tr, values in zip(trs, rows, strict=False):
        if len(values) > ncols:
            raise UsageError(
                f"table row has {len(values)} cells but the table has {ncols} columns",
                remedy=f"give the row at most {ncols} cells",
            )
        for tc, value in zip(
            tr.findall(qn("a:tc")), list(values) + [""] * (ncols - len(values)), strict=False
        ):
            set_text(tc.find(qn("a:txBody")), str(value))


M_JC, M_VAL = qn("m:jc"), qn("m:val")
_BEFORE_FILL = {qn("a:ln")}


def first_table(slide):
    """The first table graphic frame of a slide, or ValueError."""
    for shape in slide.shapes:
        if getattr(shape, "has_table", False) and shape.has_table:
            return shape._element
    raise UsageError(
        "slide has no table to copy a table style from",
        remedy="name a pattern slide that holds a table",
    )


def apply_table_style(graphic_frame_el, pattern_frame_el):
    """Give a table the look of a pattern table: its tblPr (style id + first-row/column/band flags),
    and per cell ROLE (header row / first column / body, i.e. pattern cell [min(r,1)][min(c,1)])
    its tcPr, paragraph properties, font size and run fill. Text, bold and equations are kept."""
    pat = [tr.findall(qn("a:tc")) for tr in table_rows(pattern_frame_el)]
    tbl, pat_tbl = (
        graphic_frame_el.find(".//" + qn("a:tbl")),
        pattern_frame_el.find(".//" + qn("a:tbl")),
    )
    if not pat or pat_tbl is None or tbl is None:
        raise UsageError(
            "pattern has no table to copy a table style from",
            remedy="name a pattern slide that holds a table",
        )
    old = tbl.find(qn("a:tblPr"))
    new = copy.deepcopy(pat_tbl.find(qn("a:tblPr")))
    if old is not None:
        tbl.replace(old, new)
    else:
        tbl.insert(0, new)
    for r, tr in enumerate(table_rows(graphic_frame_el)):
        prow = pat[min(r, len(pat) - 1, 1)]
        for c, tc in enumerate(tr.findall(qn("a:tc"))):
            _style_cell(tc, prow[min(c, len(prow) - 1, 1)])


def _style_cell(tc, role):
    role_ppr = role.find(".//" + qn("a:pPr"))
    role_rpr = next(role.iter(qn("a:rPr"), qn("a:endParaRPr")), None)
    size = role_rpr.get("sz") if role_rpr is not None else None
    fill = role_rpr.find(qn("a:solidFill")) if role_rpr is not None else None
    old_tcpr, new_tcpr = tc.find(qn("a:tcPr")), role.find(qn("a:tcPr"))
    if old_tcpr is not None:
        tc.remove(old_tcpr)
    if new_tcpr is not None:
        tc.append(copy.deepcopy(new_tcpr))
    algn = "l"
    for p in tc.find(qn("a:txBody")).findall(qn("a:p")):
        old = p.find(qn("a:pPr"))
        if old is not None:
            p.remove(old)
        if role_ppr is not None:
            p.insert(0, copy.deepcopy(role_ppr))
            algn = role_ppr.get("algn", "l")
        for jc in p.iter(M_JC):
            jc.set(M_VAL, JC.get(algn, "left"))
    for rpr in tc.iter(qn("a:rPr"), qn("a:endParaRPr")):
        if size:
            rpr.set("sz", size)
        for f in rpr.findall(qn("a:solidFill")):
            rpr.remove(f)
        if fill is not None:
            at = 1 if len(rpr) and rpr[0].tag in _BEFORE_FILL else 0
            rpr.insert(at, copy.deepcopy(fill))


def _math_rpr(rpr, upright):
    out = copy.deepcopy(rpr)  # bold only when the equation sits inside **...**
    out.set("i", "0" if upright else "1")
    for tag in (
        "a:latin",
        "a:ea",
        "a:cs",
        "a:sym",
        "a:hlinkClick",
        "a:hlinkMouseOver",
        "a:rtl",
        "a:extLst",
    ):
        for old in out.findall(qn(tag)):
            out.remove(old)
    for tag in (
        "a:latin",
        "a:cs",
    ):  # schema order: fills/effects ... latin ea cs (all trailing now)
        etree.SubElement(out, qn(tag), typeface=omml.MATH_FONT)
    return out


def equation(latex, rpr, display=False, jc=None):
    """An mc:AlternateContent holding the equation, to append to an a:p. `rpr` is the slot's run
    formatting (size, colour), applied to every math run in the Cambria Math font. PowerPoint
    shows a paragraph holding nothing but an equation as display math: `jc` ("left", "center",
    "right"; display default "centerGroup") aligns it, and an inline source with `jc` stays `$..$`."""
    omath = omml.latex_to_omml(latex)
    for r in omath.iter(qn("m:r")):
        for foreign in [c for c in r if not c.tag.startswith(qn("m:"))]:
            r.remove(foreign)  # MML2OMML may emit Word run properties; PowerPoint uses a:rPr
        mrpr = r.find(qn("m:rPr"))
        sty = mrpr.find(qn("m:sty")) if mrpr is not None else None
        upright = sty is not None and sty.get(qn("m:val")) == "p"
        r.insert(0 if mrpr is None else 1, _math_rpr(rpr, upright))
    alt = etree.Element(qn("mc:AlternateContent"), nsmap={"mc": NS["mc"]})
    choice = etree.SubElement(alt, qn("mc:Choice"), nsmap={"a14": NS["a14"]}, Requires="a14")
    holder = etree.SubElement(choice, qn("a14:m"))
    if display or jc:
        para = etree.SubElement(holder, qn("m:oMathPara"), nsmap={"m": NS["m"]})
        jc_el = etree.SubElement(etree.SubElement(para, qn("m:oMathParaPr")), qn("m:jc"))
        jc_el.set(qn("m:val"), jc or "centerGroup")
        para.append(omath)
    else:
        holder.append(omath)
    run = etree.SubElement(etree.SubElement(alt, qn("mc:Fallback")), qn("a:r"))
    run.append(copy.deepcopy(rpr))
    etree.SubElement(run, qn("a:t")).text = f"$${latex}$$" if display else f"${latex}$"
    return alt
