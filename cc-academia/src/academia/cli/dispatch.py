"""The one ``academia`` command: parse, then run the handler the chosen command names.

Every command body lives in its task module; each task module contributes its subparser through
``register(sub)``. This module owns what all commands share: the environment, the output streams,
``--version``, and the error contract (``error: <cause>`` / ``fix: <remedy>``, exit 2 for usage
errors and 3 for external failures).
"""

from __future__ import annotations

import argparse
import sys
from contextlib import redirect_stdout

from academia import __version__
from academia.core import log
from academia.core.errors import EXIT_USAGE, AcademiaError


def _configure_standard_streams() -> None:
    """Make human and machine CLI output portable across Windows code pages."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")


def _load_environment() -> None:
    """Read the ``.env`` files that apply (the research tree's own first), before any command runs."""
    from academia.core import environment, paths

    for candidate in paths.env_file_candidates():
        environment.load_file(candidate)


def task_modules() -> list:
    """The task modules, in the order ``academia --help`` lists them."""
    from academia.cli import doctor, docx, read, referee, review, slides, write

    return [read, write, review, referee, docx, slides, doctor]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="academia",
        description="cc-academia: literature review, writing checks, manuscript review, "
        "reviewer discovery, Word and PowerPoint documents.",
        epilog="Run `academia <task> --help` for a task's commands.",
    )
    parser.add_argument("--version", action="version", version=f"cc-academia {__version__}")
    sub = parser.add_subparsers(dest="task", metavar="<task>")
    for module in task_modules():
        module.register(sub)
    return parser


def report_error(error: AcademiaError) -> None:
    log.error(error.cause)
    if error.remedy:
        print(f"fix: {error.remedy}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    _configure_standard_streams()
    _load_environment()
    parser = build_parser()
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    handler = getattr(args, "handler", None)
    if handler is None:
        getattr(args, "task_parser", parser).print_help(sys.stderr)
        return EXIT_USAGE

    log.set_verbose(args.verbose)
    try:
        if not args.json:
            return handler(args)
        # stdout carries the payload alone; progress printed anywhere goes to stderr.
        log.set_result_stream(sys.stdout)
        with redirect_stdout(sys.stderr):
            return handler(args)
    except AcademiaError as error:
        report_error(error)
        return error.exit_code
    except KeyboardInterrupt:
        log.error("interrupted")
        return 130
    finally:
        log.set_result_stream(None)


if __name__ == "__main__":
    raise SystemExit(main())
