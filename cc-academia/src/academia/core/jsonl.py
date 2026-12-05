"""JSON Lines files: one JSON object per line, UTF-8, ``\n`` endings."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def read_jsonl(path: Path, *, tolerant: bool = False) -> list[dict[str, Any]]:
    """The records of *path*; ``[]`` when it does not exist.

    ``tolerant`` skips a line that is not a JSON object (a half-synced file)
    instead of raising ``json.JSONDecodeError``.
    """
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            if tolerant:
                continue
            raise
        if tolerant and not isinstance(record, dict):
            continue
        rows.append(record)
    return rows


def write_jsonl(path: Path, rows: list[dict[str, Any]], *, sort_keys: bool = False) -> bool:
    """Write *rows* to *path* (parents created); return whether the file changed.

    Unchanged content is not rewritten, so a synced folder does not churn.
    """
    body = "".join(json.dumps(row, ensure_ascii=False, sort_keys=sort_keys) + "\n" for row in rows)
    if path.exists() and path.read_bytes() == body.encode("utf-8"):
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body.encode("utf-8"))
    return True
