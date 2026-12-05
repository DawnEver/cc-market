"""Patch edited Markdown (from academia slides extract) back into the deck it came from.

Usage:
    academia slides reword <deck.md> <source.pptx> [output.pptx]

The transcript grammar is `mdformat`. Only anchored blocks are applied; each replaces the text of
that shape (first-run formatting, paragraph formatting and geometry preserved). Table blocks may
change row count; columns are fixed. Unknown anchors are an error. Text outside any anchor is ignored with a warning — layout
changes belong in deck.toml, not here. Writes a new file; never overwrites the source.
"""

from pathlib import Path

from pptx import Presentation

from academia.core import log, paths
from academia.core.errors import UsageError
from academia.documents.slides import lib, mdformat


def apply(md_path, source, output=None):
    source = Path(source).resolve()
    out = Path(output) if output else paths.dated_output(md_path, source)
    if out.resolve() == source:
        raise UsageError("output path is the source deck", remedy="choose another output path")
    blocks, stray = mdformat.parse(Path(md_path).read_text(encoding="utf-8"))
    for line in stray:
        log.warn(f"ignored text outside any anchor: {line[:60]!r}")

    prs = Presentation(source)
    for sid, shid, text in blocks:
        slide = prs.slides.get(sid)
        if slide is None:
            raise UsageError(
                f"anchor s{sid}/{shid}: no such slide",
                remedy="re-export the deck markdown and edit that, keeping its anchors",
            )
        if shid == "notes":
            slide.notes_slide.notes_text_frame.text = text
            continue
        shape = next((s for s in slide.shapes if s.shape_id == shid), None)
        if shape is None:
            raise UsageError(
                f"anchor s{sid}/{shid}: no such shape",
                remedy="re-export the deck markdown and edit that, keeping its anchors",
            )
        if getattr(shape, "has_table", False) and shape.has_table:
            lib.set_table(shape._element, mdformat.parse_table(text))
        elif shape.has_text_frame:
            lib.set_text(lib.shape_tx_body(shape._element), text)
        else:
            raise UsageError(
                f"anchor s{sid}/{shid}: shape {shape.name!r} holds no text",
                remedy="remove this anchor block; only text, table and notes shapes take text",
            )
    out.parent.mkdir(parents=True, exist_ok=True)
    prs.save(out)
    return out
