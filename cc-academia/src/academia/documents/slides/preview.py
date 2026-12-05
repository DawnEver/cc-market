"""Render every slide to PNG plus one contact sheet, so the agent (and you) can see the deck.

Usage:
    academia slides preview <deck.pptx> [out_dir] [--dpi 80] [--columns 3]

PowerPoint exports a PDF (documents/office_pdf.py), Ghostscript rasterises it. On Windows without
Ghostscript, PowerPoint exports the slide PNGs directly (read-only, windowless COM). Default out_dir is
<deck dir>/preview/<deck stem>/ → slide-01.png … and contact.png. Read contact.png first,
then individual slides for detail.
"""

import platform
import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

from academia.documents import office_pdf
from academia.documents.slides import powerpoint

GS_NAMES = ("gs", "gswin64c", "gswin32c")


def default_preview_dir(deck):
    deck = Path(deck)
    return deck.parent / "preview" / deck.stem


def find_ghostscript():
    return next((shutil.which(n) for n in GS_NAMES if shutil.which(n)), None)


def rasterize(pdf, out_dir, dpi=80):
    gs = find_ghostscript()
    if not gs:
        raise office_pdf.OfficeError(
            "Ghostscript not found",
            remedy="install it: brew install ghostscript (macOS) or choco install ghostscript (Windows)",
        )
    for old in out_dir.glob("slide-*.png"):
        old.unlink()
    try:
        subprocess.run(
            [
                gs,
                "-q",
                "-dNOPAUSE",
                "-dBATCH",
                "-dSAFER",
                "-sDEVICE=png16m",
                f"-r{dpi}",
                "-dTextAlphaBits=4",
                "-dGraphicsAlphaBits=4",
                "-o",
                str(out_dir / "slide-%02d.png"),
                str(pdf),
            ],
            check=True,
            timeout=300,
        )
    except subprocess.SubprocessError as error:
        raise office_pdf.OfficeError(
            f"Ghostscript failed on {pdf}: {error}",
            remedy="check the PDF opens and Ghostscript runs (gs --version), then retry",
        ) from error
    return sorted(out_dir.glob("slide-*.png"))


def contact_sheet(pages, out, columns=3, thumb_width=480, gap=12):
    thumbs = []
    for p in pages:
        with Image.open(p) as im:
            ratio = thumb_width / im.width
            thumbs.append(im.convert("RGB").resize((thumb_width, round(im.height * ratio))))
    th = max(t.height for t in thumbs)
    rows = -(-len(thumbs) // columns)
    label_h = 22
    sheet = Image.new(
        "RGB", (columns * (thumb_width + gap) + gap, rows * (th + label_h + gap) + gap), "white"
    )
    draw = ImageDraw.Draw(sheet)
    for i, t in enumerate(thumbs):
        x = gap + (i % columns) * (thumb_width + gap)
        y = gap + (i // columns) * (th + label_h + gap)
        draw.text((x, y + 4), f"Slide {i + 1}", fill="black")
        sheet.paste(t, (x, y + label_h))
        draw.rectangle(
            [x - 1, y + label_h - 1, x + t.width, y + label_h + t.height], outline="#999999"
        )
    sheet.save(out)
    return Path(out)


def preview(deck, out_dir=None, dpi=80, columns=3):
    deck = Path(deck)
    out_dir = Path(out_dir) if out_dir else default_preview_dir(deck)
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("slide-*.png"):
        old.unlink()
    if find_ghostscript() is None and platform.system() == "Windows":
        pages = powerpoint.export_png(deck, out_dir, dpi)
    else:
        pages = rasterize(office_pdf.export_pdf(deck, out_dir / f"{deck.stem}.pdf"), out_dir, dpi)
    if not pages:
        raise office_pdf.OfficeError(
            "rasterisation produced no pages",
            remedy="open the deck to check it has slides, then retry the preview",
        )
    return pages, contact_sheet(pages, out_dir / "contact.png", columns)
