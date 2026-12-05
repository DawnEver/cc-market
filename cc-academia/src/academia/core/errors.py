"""Error taxonomy.

Every wall a user can hit raises one of these, carrying its cause and its remedy: the command,
flag or action that gets past it. The remedy is a required keyword, so no wall is raised mute. The CLI prints them as ``error: <cause>`` and
``fix: <remedy>`` and exits with the class's code, which is part of the CLI contract playbooks
branch on:

===== =========================================================
 0    success
 2    usage error — bad arguments, missing workspace
 3    external failure — a source API down, rate limited or blocked; Word, PowerPoint or texcount failed
===== =========================================================
"""

from __future__ import annotations

from typing import Any

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_SOURCE = 3


class AcademiaError(RuntimeError):
    """Base class; carries the cause, the remedy and the exit code the CLI should use."""

    exit_code = 1

    def __init__(self, cause: str, *, remedy: str) -> None:
        super().__init__(cause)
        self.cause = cause
        self.remedy = remedy


class UsageError(AcademiaError):
    """The user can fix it: bad arguments, a missing file or workspace, a step not yet run."""

    exit_code = EXIT_USAGE


class ExternalError(AcademiaError):
    """Something outside cc-academia failed: a program it drives (Word, PowerPoint, texcount)."""

    exit_code = EXIT_SOURCE


class SourceError(ExternalError):
    """A scholarly data source failed.

    ``reason`` is a stable machine token (``http_429``, ``captcha_or_bot_check``,
    ``network_error``) so callers can branch without parsing prose.
    """

    def __init__(
        self,
        reason: str,
        source: str,
        details: dict[str, Any] | None = None,
        *,
        remedy: str,
    ) -> None:
        super().__init__(f"[{source}] {reason}", remedy=remedy)
        self.reason = reason
        self.source = source
        self.details = details or {}
