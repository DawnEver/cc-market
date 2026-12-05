"""Every wall teaches: a typed error names its cause and its door (the remedy)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import academia
from academia.core.errors import AcademiaError, UsageError

SRC = Path(academia.__file__).parent


def _modules() -> list[tuple[Path, ast.Module]]:
    return [(p, ast.parse(p.read_text(encoding="utf-8"))) for p in sorted(SRC.rglob("*.py"))]


def _typed_error_names(modules: list[tuple[Path, ast.Module]]) -> set[str]:
    """AcademiaError and every class in src/ that derives from it, to a fixpoint."""
    names = {"AcademiaError"}
    while True:
        grown = {
            node.name
            for _, tree in modules
            for node in ast.walk(tree)
            if isinstance(node, ast.ClassDef)
            and any(isinstance(b, ast.Name) and b.id in names for b in node.bases)
        }
        if grown <= names:
            return names
        names |= grown


def test_remedy_is_a_required_keyword():
    with pytest.raises(TypeError):
        UsageError("cause only")  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        AcademiaError("cause", "positional remedy")  # type: ignore[misc]
    assert UsageError("c", remedy="r").remedy == "r"


def test_every_typed_raise_carries_a_remedy():
    modules = _modules()
    typed = _typed_error_names(modules)
    missing = []
    for path, tree in modules:
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call)):
                continue
            func = node.exc.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
            if name not in typed:
                continue
            remedy = next((k.value for k in node.exc.keywords if k.arg == "remedy"), None)
            if remedy is None or (
                isinstance(remedy, ast.Constant) and not str(remedy.value).strip()
            ):
                missing.append(f"{path.relative_to(SRC)}:{node.lineno} {name}")
    assert not missing, "typed raise without a remedy (name the door):\n" + "\n".join(missing)
