"""The `ccxN` round-trip anchors: an invisible bookmark pair around every block of the docx, and the
same id in an HTML comment in the transcript. `extract` stamps them, `render` finds them."""

import re

from academia.documents.ooxml import qn

PREFIX = "ccx"
#: The transcript form of an anchor; group 1 is the id.
COMMENT = rf"<!--\s*({PREFIX}\d+)\s*-->"
ONLY = re.compile(rf"^{COMMENT}$")


def comment(aid):
    return f"<!-- {aid} -->"


def existing(root):
    """Every anchor id under `root` -- collected up front so a new id never collides with a bookmark
    that appears later in document order."""
    found = set()
    for bm in root.iter(qn("w:bookmarkStart")):
        name = bm.get(qn("w:name")) or ""
        if name.startswith(PREFIX):
            found.add(name)
    return found


def _new(body_elm, used_ids):
    n = 1
    while f"{PREFIX}{n}" in used_ids:
        n += 1
    aid = f"{PREFIX}{n}"
    used_ids.add(aid)
    start = body_elm.makeelement(qn("w:bookmarkStart"), {qn("w:id"): str(n), qn("w:name"): aid})
    end = body_elm.makeelement(qn("w:bookmarkEnd"), {qn("w:id"): str(n)})
    return aid, start, end


def anchor_block(body_elm, block_elm, used_ids):
    """Wrap a body-level element (a table) in an anchor bookmark pair; return the id. Reuses the
    bookmark if the block is already preceded by one."""
    prev = block_elm.getprevious()
    if prev is not None and prev.tag == qn("w:bookmarkStart"):
        name = prev.get(qn("w:name")) or ""
        if name.startswith(PREFIX):
            used_ids.add(name)
            return name
    aid, start, end = _new(body_elm, used_ids)
    block_elm.addprevious(start)
    block_elm.addnext(end)
    return aid


def anchor_paragraph(body_elm, p_elm, used_ids):
    """Anchor inside the paragraph so empty paragraphs can be found too. The bookmark goes after
    w:pPr (Word schema order: pPr, then markup and runs). Reuses an existing anchor."""
    for bm in p_elm.findall(qn("w:bookmarkStart")):
        name = bm.get(qn("w:name")) or ""
        if name.startswith(PREFIX):
            used_ids.add(name)
            return name
    aid, start, end = _new(body_elm, used_ids)
    ppr = p_elm.find(qn("w:pPr"))
    if ppr is not None:
        ppr.addnext(start)
    else:
        p_elm.insert(0, start)
    p_elm.append(end)
    return aid


def _block_anchors(root, found):
    for bm in root.iter(qn("w:bookmarkStart")):
        name = bm.get(qn("w:name")) or ""
        if not name.startswith(PREFIX):
            continue
        parent = bm.getparent()
        if parent.tag == qn("w:p"):
            found[name] = ("p", parent)
        else:
            nxt = bm.getnext()
            if nxt is not None and nxt.tag in (qn("w:p"), qn("w:tbl")):
                found[name] = (nxt.tag.rsplit("}", 1)[-1], nxt)


#: (transcript label, python-docx Section attribute) of every header and footer kind a section can carry.
HEADER_FOOTER_KINDS = (
    ("HEADER", "header"),
    ("FIRST PAGE HEADER", "first_page_header"),
    ("EVEN PAGE HEADER", "even_page_header"),
    ("FOOTER", "footer"),
    ("FIRST PAGE FOOTER", "first_page_footer"),
    ("EVEN PAGE FOOTER", "even_page_footer"),
)


def headers_footers(doc):
    """[(label, header or footer)] for each default, first-page and even-page header/footer part a
    section's sectPr references, each part once (sections may share one).

    A kind without a reference inherits (or has none); python-docx would create a part on first
    access to its content, so it is skipped -- reading never adds a part to the package."""
    out, seen = [], set()
    for section in doc.sections:
        for label, attr in HEADER_FOOTER_KINDS:
            container = getattr(section, attr)
            if container.is_linked_to_previous or container.part in seen:
                continue
            seen.add(container.part)
            out.append((label, container))
    return out


def anchor_map(doc):
    """{anchor id: ("p" | "tbl", element)} over the body, headers and footers."""
    found = {}
    _block_anchors(doc.element.body, found)
    for _, container in headers_footers(doc):
        _block_anchors(container._element, found)
    return found
