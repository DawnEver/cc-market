"""PowerPoint-only automation: every slide as a PNG through PowerPoint itself (Windows COM, read-only and
windowless), for a preview without Ghostscript. Deck -> PDF is `documents.office_pdf`."""

import platform
from pathlib import Path

from academia.documents.office_pdf import OfficeError, win32_client


def export_png(deck, out_dir, dpi=80):
    """Windows only: PowerPoint exports every slide as out_dir/slide-NN.png (no Ghostscript)."""
    if platform.system() != "Windows":
        raise OfficeError(
            "direct PNG export needs PowerPoint on Windows",
            remedy="install Ghostscript (gs on PATH) to rasterise the PDF instead",
        )
    deck, out_dir = Path(deck).resolve(), Path(out_dir).resolve()
    app = win32_client().Dispatch("PowerPoint.Application")
    pres = app.Presentations.Open(str(deck), ReadOnly=True, Untitled=False, WithWindow=False)
    try:
        w = round(pres.PageSetup.SlideWidth * dpi / 72)  # slide size is in points
        h = round(pres.PageSetup.SlideHeight * dpi / 72)
        pages = []
        for i in range(1, pres.Slides.Count + 1):
            page = out_dir / f"slide-{i:02d}.png"
            pres.Slides(i).Export(str(page), "PNG", w, h)
            pages.append(page)
    finally:
        pres.Close()
    return pages
