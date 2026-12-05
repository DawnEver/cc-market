"""Argument parsing and dispatch.

Deliberately thin: every command body lives in its domain module; this module only
builds parsers and routes to handlers.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable

from academia import __version__
from academia.core import log
from academia.core.errors import EXIT_USAGE, AcademiaError

Handler = Callable[[argparse.Namespace], int]


def _configure_standard_streams() -> None:
    """Make human and machine CLI output portable across Windows code pages."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")


def _load_environment() -> None:
    """Read the ``.env`` files that apply, before any command body runs.

    Every console script reaches its handler through :func:`_dispatch`, so one
    call here covers all of them and a new one cannot forget it. Until it
    existed, only the Zotero and AI helpers loaded an env file, and they looked
    under the plugin root — which in an installed plugin holds no ``.env``. The
    documented location, the research tree's own file, was never read, so an
    operator could set a key there and be told by the API it was missing.
    """
    from academia.core import environment, paths

    for candidate in paths.env_file_candidates():
        environment.load_file(candidate)


def add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON on stdout.")
    parser.add_argument("-v", "--verbose", action="store_true", help="Verbose progress on stderr.")


def build_academia_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="academia",
        description="cc-academia maintenance commands.",
    )
    parser.add_argument("--version", action="version", version=f"cc-academia {__version__}")
    sub = parser.add_subparsers(dest="command")

    doctor = sub.add_parser(
        "doctor", help="Check the environment: paths, config, database, sources."
    )
    add_common(doctor)

    db = sub.add_parser("db", help="Manage the accumulating scholarly database.")
    db_sub = db.add_subparsers(dest="db_command")
    for name, help_text in (
        ("init", "Create the database and apply the schema."),
        ("stats", "Row counts per table."),
        ("vacuum", "Compact the database file."),
    ):
        child = db_sub.add_parser(name, help=help_text)
        add_common(child)

    return parser


def _dispatch(
    parser: argparse.ArgumentParser, handlers: dict[str, Handler], argv: list[str] | None
) -> int:
    _load_environment()
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    if not getattr(args, "command", None):
        parser.print_help()
        return EXIT_USAGE

    log.set_verbose(getattr(args, "verbose", False))
    handler = handlers.get(args.command)
    if handler is None:
        parser.print_help()
        return EXIT_USAGE

    try:
        return handler(args)
    except AcademiaError as error:
        log.error(str(error))
        return error.exit_code
    except KeyboardInterrupt:
        log.error("interrupted")
        return 130


def _academia_handlers() -> dict[str, Handler]:
    from academia.cli import doctor as doctor_cmd

    return {
        "doctor": doctor_cmd.run,
        "db": doctor_cmd.run_db,
    }


def main(argv: list[str] | None = None) -> int:
    _configure_standard_streams()
    return _dispatch(build_academia_parser(), _academia_handlers(), argv)


def read_main(argv: list[str] | None = None) -> int:
    _configure_standard_streams()
    from academia.cli import read as read_cli

    return _dispatch(read_cli.build_parser(), read_cli.handlers(), argv)


def review_main(argv: list[str] | None = None) -> int:
    _configure_standard_streams()
    from academia.cli import review as review_cli

    return _dispatch(review_cli.build_parser(), review_cli.handlers(), argv)


def write_main(argv: list[str] | None = None) -> int:
    _configure_standard_streams()
    from academia.cli import write as write_cli

    return _dispatch(write_cli.build_parser(), write_cli.handlers(), argv)


def docx_main(argv: list[str] | None = None) -> int:
    _configure_standard_streams()
    from academia.cli import docx as docx_cli

    return _dispatch(docx_cli.build_parser(), docx_cli.handlers(), argv)


def slides_main(argv: list[str] | None = None) -> int:
    _configure_standard_streams()
    from academia.cli import slides as slides_cli

    return _dispatch(slides_cli.build_parser(), slides_cli.handlers(), argv)


def referee_main(argv: list[str] | None = None) -> int:
    _configure_standard_streams()
    from academia.cli import referee as referee_cli

    return _dispatch(referee_cli.build_parser(), referee_cli.handlers(), argv)


if __name__ == "__main__":
    raise SystemExit(main())
