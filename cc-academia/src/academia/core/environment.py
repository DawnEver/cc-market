"""The ONE place cc-academia touches the process environment (ENV-IS-READ-ONCE, dev_lab.dev.envreads).

Every other module asks here, by variable name, for a typed value: :func:`text` (stripped, ``""`` when unset),
:func:`path` (``None`` when unset) or :func:`flag`. The environment holds only what the operator or the OS offers
as a variable -- API keys, override directories, the OS state directories -- and the ``.env`` files an operator
keeps are folded in by :func:`load_file` without ever overriding an exported value.

Read at call time, not snapshotted: a ``.env`` loaded after import, or a provider key bridged for litellm
(:func:`provide`), is seen by the next read.
"""

from __future__ import annotations

import os
from pathlib import Path

__all__ = ["flag", "load_file", "path", "provide", "text"]

_TRUE = frozenset({"1", "true", "on", "yes"})


def text(name: str, default: str = "") -> str:
    """*name*'s value, stripped; *default* when it is unset or blank."""
    return os.environ.get(name, "").strip() or default


def path(name: str) -> Path | None:
    """*name* as a user-expanded path, or ``None`` when it is unset or blank."""
    raw = text(name)
    return Path(raw).expanduser() if raw else None


def flag(name: str) -> bool:
    """Whether *name* is switched on (``1``, ``true``, ``on`` or ``yes``, any case)."""
    return text(name).lower() in _TRUE


def provide(name: str, value: str) -> None:
    """Set *name* to *value* unless the process already has it -- for a library that reads only the environment."""
    os.environ.setdefault(name, value)


def load_file(file: Path) -> bool:
    """Fold a ``.env`` file into the environment; report whether it existed.

    ``setdefault``, so anything already exported in the shell wins. A file is a
    fallback for the machine's defaults, never an override of the person running
    the command -- and loading one can never surprise a caller who set the
    variable deliberately.
    """
    if not file.is_file():
        return False
    for raw in file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        provide(key.strip(), value.strip().strip('"').strip("'"))
    return True
