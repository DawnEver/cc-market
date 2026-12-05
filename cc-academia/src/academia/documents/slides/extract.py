"""Transcribe every text-bearing shape of a deck to anchored Markdown, for wording edits.

Usage:
    academia slides extract <deck.pptx> [output.md]

Each block starts with `<!-- s<slide_id>/<shape_id> -->` (the round-trip map; academia slides reword
patches text back by these ids). Text keeps indent levels (two spaces per level) and **bold**
runs; tables become Markdown tables. The grammar is `mdformat`. Geometry is not part of this
format — use deck.toml for layout. Never modifies the input deck.
"""

from pathlib import Path

from pptx import Presentation

from academia.documents.slides import lib, mdformat


def _blocks(slide):
    for shape in lib.reading_order(list(slide.shapes)):
        kind = lib.classify(shape)
        key = (slide.slide_id, shape.shape_id)
        if kind == "table":
            yield key, lib.get_table(shape._element)
        elif kind in ("title", "text") and shape.has_text_frame:
            yield key, lib.get_text(lib.shape_tx_body(shape._element))
    if slide.has_notes_slide and slide.notes_slide.notes_text_frame.text.strip():
        yield (slide.slide_id, "notes"), slide.notes_slide.notes_text_frame.text


def transcribe(path):
    """The deck at `path` as an anchored Markdown transcript (`mdformat`)."""
    prs = Presentation(path)
    slides = [
        (n, slide.slide_layout.name, list(_blocks(slide)))
        for n, slide in enumerate(prs.slides, start=1)
    ]
    return mdformat.render(Path(path).name, slides)
