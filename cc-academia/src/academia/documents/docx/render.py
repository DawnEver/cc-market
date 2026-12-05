"""markdown → docx patch-back renderer.

Reads a `academia docx extract` transcript (.md), walks the ORIGINAL template .docx
(which still carries the `ccxN` bookmarks), and patches each anchored block
with the md's content. Original layout and styles survive; unanchored
(new) blocks are inserted after the previous anchored block.

Usage:  academia docx render <input.md> <template.docx> [output.docx] [--author NAME]
            [--revision-granularity word|block] [--block-section TITLE]... [--no-track-changes]

Review mode is the default: every change is a tracked change stamped with the
`Revision` author and time, so the user can accept or reject it in Word's
Review pane. At `word` granularity (default) a changed paragraph is diffed
word by word: unchanged words keep their runs, removed words become w:del in
their original formatting, added words become w:ins formatted like their
neighbouring run. At `block` granularity the whole old paragraph is a w:del
beside the whole new one as w:ins. Inserted paragraphs and table rows, and deleted ones,
are revisions too. Blocks whose md content equals the template's current
text are left untouched (no revision). A `revision` of None writes a clean
copy — only when the user explicitly asks for one: the same tracked render with
every revision it wrote accepted, so clean and tracked never diverge.
"""

import os

from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph

from academia.core.errors import UsageError
from academia.documents.docx import anchors, transcript
from academia.documents.docx.revisions import (
    Revision,
    delete_block,
    enable_track_revisions,
    highest_id,
)
from academia.documents.docx.sync import insert_block, set_paragraph_md, sync_table


def render(md_path, docx_path, out_path, revision):
    """Patch `md_path` into a copy of `docx_path` at `out_path`. `revision` (a
    `Revision`) writes every change as a tracked change; None writes a clean copy."""
    template_path = os.path.normcase(os.path.abspath(docx_path))
    output_path = os.path.normcase(os.path.abspath(out_path))
    same_file = template_path == output_path
    if not same_file and os.path.exists(out_path):
        same_file = os.path.samefile(docx_path, out_path)
    if same_file:
        raise UsageError(
            "output path is the template docx", remedy="choose a different output path"
        )

    with open(md_path, encoding="utf-8") as f:
        md_text = f.read()
    doc = Document(docx_path)
    rev = revision or Revision.now("")
    if revision is not None:
        enable_track_revisions(doc)
    rev.start_ids_after(highest_id(doc))
    body_elm = doc.element.body
    found = anchors.anchor_map(doc)
    link_part = doc.part

    blocks = transcript.parse(md_text)
    md_dir = os.path.dirname(os.path.abspath(md_path))
    for block in blocks:  # image paths are relative to the md file
        if block["kind"] == "image":
            block["paths"] = [os.path.join(md_dir, p) for p in block["paths"]]
    anchor_errors = []
    for block in blocks:
        anchor = block["anchor"]
        if not anchor:
            continue
        entry = found.get(anchor)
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
        raise UsageError(
            "invalid markdown anchors: " + "; ".join(anchor_errors),
            remedy="restore the anchors exactly as the exported markdown wrote them",
        )

    kept = {block["anchor"] for block in blocks if block["anchor"]}
    for name, (kind, elm) in found.items():
        if name not in kept:
            delete_block(kind, elm, rev)

    cursor = None
    granularity = None  # None: the revision's own; "block" inside a block section
    for block in blocks:
        if block["kind"] in ("heading", "para"):
            if rev.starts_block_section(block.get("text", "")):
                granularity = "block"
            elif block["kind"] == "heading":
                granularity = None
        if block["anchor"]:
            entry = found.get(block["anchor"])
            kind, elm = entry
            if kind == "p" and block["kind"] != "table":
                p = Paragraph(elm, doc)
                set_paragraph_md(p, block.get("text", ""), link_part, rev, granularity)
            elif kind == "tbl" and block["kind"] == "table":
                sync_table(Table(elm, doc), block["rows"], link_part, rev=rev)
            if elm.getparent() is body_elm:  # only body blocks position inserts
                cursor = elm
        else:
            if cursor is None:
                cursor = body_elm[0]
            cursor = insert_block(doc, body_elm, cursor, block, link_part, rev=rev)

    if revision is None:
        rev.accept(body_elm)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    doc.save(out_path)
    return out_path
