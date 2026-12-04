"""``academia-slides`` — template-faithful PowerPoint decks.

A ``deck.toml`` spec pours figures, text and tables into slots of the user's own template slides;
every build is linted and rendered to be looked at. Command bodies live in
``academia.documents.slides``; this module only parses arguments and reports results.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

from academia.core.errors import UsageError


def build_parser() -> argparse.ArgumentParser:
    from academia import __version__

    parser = argparse.ArgumentParser(
        prog="academia-slides",
        description="Template-faithful decks: inspect, build, lint, preview, restyle, pdf; extract/reword "
        "for wording edits of an existing deck.",
    )
    parser.add_argument("--version", action="version", version=f"cc-academia slides {__version__}")
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("inspect", help="Slide size, layouts, shapes, geometry and slot labels.")
    p.add_argument("deck")
    p.add_argument("--slides", help="Comma-separated 1-based slide numbers.")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("build", help="deck.toml + template -> a new dated deck in the task's out/.")
    p.add_argument("spec")
    p.add_argument("output", nargs="?")

    p = sub.add_parser("lint", help="Deterministic layout checks (exit 1 on errors).")
    p.add_argument("deck")
    p.add_argument("--strict", action="store_true", help="Warnings also fail.")

    p = sub.add_parser(
        "preview", help="Per-slide PNGs and contact.png via PowerPoint + Ghostscript."
    )
    p.add_argument("deck")
    p.add_argument("out_dir", nargs="?")
    p.add_argument("--dpi", type=int, default=80)
    p.add_argument("--columns", type=int, default=3)

    p = sub.add_parser(
        "restyle",
        help="Give the tables of an existing deck the style of the first table on a pattern slide.",
    )
    p.add_argument("deck")
    p.add_argument("--pattern-slide", type=int, required=True)
    p.add_argument("--slides", required=True, help="Comma-separated 1-based slide numbers.")
    p.add_argument("-o", "--output", required=True)

    p = sub.add_parser("pdf", help="Export a deck to PDF via PowerPoint. On demand only.")
    p.add_argument("deck")
    p.add_argument("output", nargs="?")

    p = sub.add_parser("extract", help="Anchored Markdown of every text shape, table and note.")
    p.add_argument("deck")
    p.add_argument("output", nargs="?", help="Default: stdout.")

    p = sub.add_parser("reword", help="Patch edited Markdown wording back into its source deck.")
    p.add_argument("markdown")
    p.add_argument("source")
    p.add_argument("output", nargs="?")
    return parser


def run_inspect(args: argparse.Namespace) -> int:
    from academia.documents.slides import inspect

    only = {int(x) for x in args.slides.split(",")} if args.slides else None
    info = inspect.inspect(args.deck, only)
    sys.stdout.write(
        json.dumps(info, indent=2, ensure_ascii=False) + "\n"
        if args.json
        else inspect.to_markdown(info)
    )
    return 0


def run_build(args: argparse.Namespace) -> int:
    from academia.documents.slides import build

    try:
        print(build.build(args.spec, args.output))
    except (ValueError, FileNotFoundError) as error:
        raise UsageError(str(error)) from error
    return 0


def run_lint(args: argparse.Namespace) -> int:
    from academia.documents.slides import lint

    issues = lint.lint(args.deck)
    for issue in issues:
        print(issue)
    errors = sum(i.severity == "error" for i in issues)
    print(f"{errors} error(s), {len(issues) - errors} warning(s)")
    return 1 if errors or (args.strict and issues) else 0


def run_restyle(args: argparse.Namespace) -> int:
    from academia.documents.slides import restyle

    slides = [int(s) for s in args.slides.split(",")]
    try:
        count = restyle.restyle(args.deck, args.pattern_slide, slides, args.output)
    except ValueError as error:
        raise UsageError(str(error)) from error
    print(f"{args.output}: {count} table(s) restyled")
    return 0


def _render_failure(error: Exception) -> UsageError:
    return UsageError(f"render failed: {error}")


def run_preview(args: argparse.Namespace) -> int:
    from academia.documents.slides import powerpoint, preview

    try:
        pages, sheet = preview.preview(args.deck, args.out_dir, args.dpi, args.columns)
    except (powerpoint.PowerPointError, subprocess.SubprocessError) as error:
        raise _render_failure(error) from error
    print(f"{len(pages)} slide(s) -> {sheet.parent}")
    print(sheet)
    return 0


def run_pdf(args: argparse.Namespace) -> int:
    from academia.documents.slides import powerpoint

    try:
        print(powerpoint.export_pdf(args.deck, args.output))
    except (powerpoint.PowerPointError, subprocess.SubprocessError) as error:
        raise _render_failure(error) from error
    return 0


def run_extract(args: argparse.Namespace) -> int:
    from academia.documents.slides import extract

    md = extract.to_markdown(args.deck)
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(md, encoding="utf-8")
        print(out)
    else:
        sys.stdout.write(md)
    return 0


def run_reword(args: argparse.Namespace) -> int:
    from academia.documents.slides import reword

    try:
        print(reword.apply(args.markdown, args.source, args.output))
    except ValueError as error:
        raise UsageError(str(error)) from error
    return 0


def handlers() -> dict:
    commands = {
        "inspect": run_inspect,
        "build": run_build,
        "lint": run_lint,
        "preview": run_preview,
        "restyle": run_restyle,
        "pdf": run_pdf,
        "extract": run_extract,
        "reword": run_reword,
    }
    return {name: _needs_extra(run) for name, run in commands.items()}


def _needs_extra(run):
    """Name the missing extra instead of failing on an import deep inside a command."""

    def guarded(args: argparse.Namespace) -> int:
        if importlib.util.find_spec("pptx") is None:
            raise UsageError(
                "academia-slides requires the 'slides' extra: "
                'uv sync --project "<plugin-root>" --extra slides'
            )
        return run(args)

    return guarded
