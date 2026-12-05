"""Page count of a compiled PDF against the venue limit (dimension document.page-limit;
reference.inside-page-limit says whether references count), and whether the PDF is newer
than every source beside it (rule document.compile-read-pages).

Command: ``academia-write page-budget`` (cli/write.py).
"""

from __future__ import annotations

import contextlib
import re
import zlib
from datetime import UTC, datetime
from pathlib import Path

from academia.knowledge.resolve import Config, dim

CHECKS = ["page-limit", "pdf-fresh"]
#: Sources whose edit a compiled PDF must postdate.
SOURCES = ("*.tex", "*.bib", "*.sty", "*.cls")
_PAGE = re.compile(rb"/Type\s*/Page(?![s\w])")


def count_pages(buf: bytes) -> int:
    """Count page objects in a PDF, including compressed object streams."""
    n = len(_PAGE.findall(buf))
    pos = 0
    rx = re.compile(rb"stream\r?\n")
    while True:
        m = rx.search(buf, pos)
        if not m:
            break
        start = m.end()
        end = buf.find(b"endstream", start)
        if end < 0:
            break
        with contextlib.suppress(zlib.error):  # not a Flate stream
            n += len(_PAGE.findall(zlib.decompressobj().decompress(buf[start:end])))
        pos = end
    return n


def pages_from_log(log: str) -> int | None:
    """Pages from a LaTeX log ("Output written on main.pdf (6 pages"), else None."""
    m = re.search(r"Output written on .*?\((\d+) pages?", log, re.DOTALL)
    return int(m.group(1)) if m else None


def newer_source(pdf: Path) -> Path | None:
    """The newest LaTeX source under the PDF's folder edited after the PDF, else None."""
    built = pdf.stat().st_mtime
    newer = [
        f
        for pat in SOURCES
        for f in pdf.parent.rglob(pat)
        if f.stat().st_mtime > built
        and not any(part.startswith(".") for part in f.relative_to(pdf.parent).parts)
    ]
    return max(newer, key=lambda f: f.stat().st_mtime, default=None)


def page_budget(cfg: Config, pdf: Path) -> dict:
    """Page count of a compiled PDF against the venue limit, and the newest source it predates:
    {pdf, pdfTime, pages, limit, referencesInside, over, staleAgainst, defaults}."""
    used: set[str] = set()
    limit = dim(cfg, "document.page-limit", used)
    refs_inside = dim(cfg, "reference.inside-page-limit", used)
    pages = count_pages(pdf.read_bytes())
    log = pdf.with_suffix(".log")
    if not pages and log.exists():
        pages = pages_from_log(log.read_text(encoding="latin-1")) or 0
    stale = newer_source(pdf)
    pdf_time = (
        datetime.fromtimestamp(round(pdf.stat().st_mtime_ns / 1e6) / 1000, UTC)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )
    return {
        "pdf": str(pdf),
        "pdfTime": pdf_time,
        "pages": pages,
        "limit": limit,
        "referencesInside": refs_inside,
        "over": limit != "none" and pages > int(limit),
        "staleAgainst": str(stale) if stale else None,
        "defaults": sorted(used),
    }
