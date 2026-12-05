"""What every task module uses to contribute its commands to the one ``academia`` parser.

A task (``read``, ``write``, ...) is a subparser of ``academia``; its commands are subparsers of
the task, each carrying the common flags and the handler the dispatcher calls.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from typing import Any

from academia.core import log

Handler = Callable[[argparse.Namespace], int]


def add_common(parser: argparse.ArgumentParser, json_into: Any = None) -> None:
    """``--json`` and ``-v/--verbose``; ``json_into`` puts ``--json`` in a mutually exclusive group."""
    (json_into or parser).add_argument(
        "--json", action="store_true", help="Emit machine-readable JSON on stdout."
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Verbose progress on stderr.")


def add_task(sub: Any, name: str, help: str, **kwargs: Any) -> Any:
    """Add task *name* to ``academia``; return the subparsers its commands are added to."""
    task = sub.add_parser(name, help=help, description=kwargs.pop("description", help), **kwargs)
    task.set_defaults(handler=None, task_parser=task)
    return task.add_subparsers(dest="command", metavar="<command>")


def add_command(
    commands: Any, name: str, handler: Handler, *, common: bool = True, **kwargs: Any
) -> argparse.ArgumentParser:
    """Add command *name* run by *handler*; with the common flags unless ``common=False``."""
    parser = commands.add_parser(name, **kwargs)
    parser.set_defaults(handler=handler)
    if common:
        add_common(parser)
    return parser


def report(args: argparse.Namespace, payload: Any, text: str) -> None:
    """The result: *payload* as JSON under ``--json``, else *text* for a human."""
    if args.json:
        log.emit(payload)
    else:
        print(text)
