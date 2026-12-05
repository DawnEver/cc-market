"""The ``academia`` command line: one console script, one subparser per task.

``academia <task> <command>``, where task is read, write, review, referee, docx, slides, doctor
or db. ``academia-zotero-mcp`` (the Zotero MCP server launcher) is a separate script.
"""

from __future__ import annotations

from academia.cli.dispatch import main

__all__ = ["main"]
