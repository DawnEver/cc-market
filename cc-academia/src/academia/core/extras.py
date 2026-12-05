"""The optional extras of cc-academia: which module proves each one is installed, and the one refusal
a command gives when its extra is missing (naming this installation's plugin root, so the remedy can be
pasted as it stands)."""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Callable

from academia.core import paths
from academia.core.errors import UsageError

__all__ = ["MODULES", "installed", "require", "requiring"]

#: extra name (pyproject optional-dependencies) -> the module it installs.
MODULES = {
    "ai": "litellm",
    "acquire": "requests",
    "browser": "playwright",
    "pdf": "paper_pdf_ingest",
    "plot": "matplotlib",
    "zotero": "pyzotero",
    "embed": "numpy",
    "docx": "docx",
    "slides": "pptx",
}


def installed(extra: str) -> bool:
    """Whether *extra*'s module can be imported (already imported counts)."""
    module = MODULES[extra]
    return module in sys.modules or importlib.util.find_spec(module) is not None


def require(extra: str, what: str) -> None:
    """Raise UsageError naming the extra and the exact install command when *extra* is missing."""
    if not installed(extra):
        raise UsageError(
            f"{what} requires the '{extra}' extra",
            remedy=f'uv sync --project "{paths.plugin_root()}" --extra {extra}',
        )


def requiring[T](extra: str, what: str, run: Callable[..., T]) -> Callable[..., T]:
    """*run* guarded by :func:`require`: the missing extra is named before any import fails deep inside."""

    def guarded(*args, **kwargs) -> T:
        require(extra, what)
        return run(*args, **kwargs)

    return guarded
