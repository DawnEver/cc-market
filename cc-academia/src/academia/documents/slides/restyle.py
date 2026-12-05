"""Give the tables of an existing deck the deck's own table style, copied from a pattern table.

Usage:
    academia slides restyle <deck.pptx> --pattern-slide 40 --slides 23,24 -o <out.pptx>

The first table on --pattern-slide is the style source (lib.apply_table_style: tblPr +
style id, and per cell role -- header row / first column / body -- tcPr, alignment, font size,
run fill). Every table on --slides is restyled; text, bold and equations are kept. Writes a NEW
file; nothing else in the deck changes.
"""

from pathlib import Path

from pptx import Presentation

from academia.core.errors import UsageError
from academia.documents.slides import lib


def restyle(deck, pattern_slide, slides, out):
    if Path(out).resolve() == Path(deck).resolve():
        raise UsageError("output path is the input deck", remedy="choose another output path")
    prs = Presentation(deck)
    n = len(prs.slides)
    for k in [pattern_slide, *slides]:
        if not 1 <= k <= n:
            raise UsageError(
                f"slide {k} out of range 1..{n}", remedy=f"use slide numbers from 1 to {n}"
            )
    source = lib.first_table(prs.slides[pattern_slide - 1])
    count = 0
    for k in slides:
        for shape in prs.slides[k - 1].shapes:
            if getattr(shape, "has_table", False) and shape.has_table:
                lib.apply_table_style(shape._element, source)
                count += 1
    if not count:
        raise UsageError(f"no table on slides {slides}", remedy="name slides that hold a table")
    prs.save(out)
    return count
