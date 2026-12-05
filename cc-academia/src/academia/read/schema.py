"""Loading the workspace's TOML and JSON files."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import rtoml

from academia.core.errors import UsageError
from academia.read.models import retired_fields


def load_data(path: Path) -> Any:
    """Load TOML (``.toml``) or JSON (any other suffix) data from path."""
    with path.open("r", encoding="utf-8") as f:
        if path.suffix.lower() == ".toml":
            return rtoml.load(f)
        return json.load(f)


def load_table(path: Path) -> dict[str, Any]:
    """A workspace file's top-level table; a file still carrying a retired field
    stops here and names the one-time repair."""
    data = load_data(path)
    if not isinstance(data, dict):
        raise UsageError(
            f"{path} must contain a TOML table",
            remedy=f"rewrite {path.name} as key = value tables, or run `academia read repair --topic {path.parent.name}`",
        )
    retired = retired_fields(path.name, data)
    if retired:
        raise UsageError(
            f"{path} still has retired field(s): {', '.join(retired)}",
            remedy=f"run once: academia read repair --topic {path.parent.name}",
        )
    return data


def load_model[T](cls: type[T], path: Path) -> T:
    """*path* parsed into the dataclass *cls* that defines its schema (models.py)."""
    try:
        return cls.from_dict(load_table(path))  # type: ignore[attr-defined]
    except ValueError as error:
        raise UsageError(
            f"{path}: {error}", remedy=f"correct that field in {path.name} and rerun"
        ) from error


def require_keys(data: dict, *keys: str) -> list[str]:
    """Check that *data* has all *keys*. Returns list of missing key names."""
    return [k for k in keys if k not in data]
