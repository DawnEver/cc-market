"""CLI entry points.

Seven console scripts share one dispatcher:

* ``academia``   — cross-cutting maintenance (doctor, db, repair, release checks)
* ``academia-read`` — the systematic literature review pipeline
* ``academia-review``  — manuscript review ingest and status
* ``academia-write``   — manuscript writing checks over the knowledge base
* ``academia-referee``   — reviewer discovery
* ``academia-docx``   — Word <-> Markdown round trip with tracked changes
* ``academia-slides``   — template-faithful PowerPoint decks
"""

from __future__ import annotations

from academia.cli.dispatch import (
    docx_main,
    main,
    read_main,
    referee_main,
    review_main,
    slides_main,
    write_main,
)

__all__ = [
    "docx_main",
    "main",
    "read_main",
    "referee_main",
    "review_main",
    "slides_main",
    "write_main",
]
