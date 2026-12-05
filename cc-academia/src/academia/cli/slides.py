"""``academia slides`` — template-faithful PowerPoint decks.

A ``deck.toml`` spec pours figures, text and tables into slots of the user's own template slides;
every build is linted and rendered to be looked at. Command bodies live in
``academia.documents.slides``; this module only parses arguments and reports results.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict
from pathlib import Path

from academia.cli.common import add_command, add_task, report
from academia.core import extras, log


def register(sub) -> None:
    commands = add_task(
        sub,
        "slides",
        help="Template-faithful decks: inspect, build, lint, preview, restyle, pdf; extract/reword "
        "for wording edits of an existing deck.",
    )

    def command(name: str, run, **kwargs) -> argparse.ArgumentParser:
        guarded = extras.requiring("slides", "academia slides", run)
        return add_command(commands, name, guarded, **kwargs)

    p = command(
        "inspect", run_inspect, help="Slide size, layouts, shapes, geometry and slot labels."
    )
    p.add_argument("deck")
    p.add_argument("--slides", help="Comma-separated 1-based slide numbers.")

    p = command(
        "build", run_build, help="deck.toml + template -> a new dated deck in the task's out/."
    )
    p.add_argument("spec")
    p.add_argument("output", nargs="?")

    p = command("lint", run_lint, help="Deterministic layout checks (exit 1 on errors).")
    p.add_argument("deck")
    p.add_argument("--strict", action="store_true", help="Warnings also fail.")

    p = command(
        "preview", run_preview, help="Per-slide PNGs and contact.png via PowerPoint + Ghostscript."
    )
    p.add_argument("deck")
    p.add_argument("out_dir", nargs="?")
    p.add_argument("--dpi", type=int, default=80)
    p.add_argument("--columns", type=int, default=3)

    p = command(
        "restyle",
        run_restyle,
        help="Give the tables of an existing deck the style of the first table on a pattern slide.",
    )
    p.add_argument("deck")
    p.add_argument("--pattern-slide", type=int, required=True)
    p.add_argument("--slides", required=True, help="Comma-separated 1-based slide numbers.")
    p.add_argument("-o", "--output", required=True)

    p = command("pdf", run_pdf, help="Export a deck to PDF via PowerPoint. On demand only.")
    p.add_argument("deck")
    p.add_argument("output", nargs="?")

    p = command(
        "extract", run_extract, help="Anchored Markdown of every text shape, table and note."
    )
    p.add_argument("deck")
    p.add_argument("output", nargs="?", help="Default: stdout.")

    p = command(
        "reword", run_reword, help="Patch edited Markdown wording back into its source deck."
    )
    p.add_argument("markdown")
    p.add_argument("source")
    p.add_argument("output", nargs="?")


def run_inspect(args: argparse.Namespace) -> int:
    from academia.documents.slides import inspect

    only = {int(x) for x in args.slides.split(",")} if args.slides else None
    info = inspect.inspect(args.deck, only)
    if args.json:
        log.emit(info)
    else:
        print(inspect.report_markdown(info), end="")
    return 0


def run_build(args: argparse.Namespace) -> int:
    from academia.documents.slides import build

    deck = build.build(args.spec, args.output)
    report(args, {"deck": str(deck)}, str(deck))
    return 0


def run_lint(args: argparse.Namespace) -> int:
    from academia.documents.slides import lint

    issues = lint.lint(args.deck)
    errors = sum(i.severity == "error" for i in issues)
    lines = [str(issue) for issue in issues]
    lines.append(f"{errors} error(s), {len(issues) - errors} warning(s)")
    payload = {
        "deck": args.deck,
        "issues": [{**asdict(i), "severity": i.severity} for i in issues],
        "errors": errors,
        "warnings": len(issues) - errors,
    }
    report(args, payload, "\n".join(lines))
    return 1 if errors or (args.strict and issues) else 0


def run_restyle(args: argparse.Namespace) -> int:
    from academia.documents.slides import restyle

    slides = [int(s) for s in args.slides.split(",")]
    count = restyle.restyle(args.deck, args.pattern_slide, slides, args.output)
    report(
        args,
        {"deck": args.output, "tables_restyled": count},
        f"{args.output}: {count} table(s) restyled",
    )
    return 0


def run_preview(args: argparse.Namespace) -> int:
    from academia.documents.slides import preview

    pages, sheet = preview.preview(args.deck, args.out_dir, args.dpi, args.columns)
    payload = {"pages": [str(p) for p in pages], "contact_sheet": str(sheet)}
    report(args, payload, f"{len(pages)} slide(s) -> {sheet.parent}\n{sheet}")
    return 0


def run_pdf(args: argparse.Namespace) -> int:
    from academia.documents import office_pdf

    path = office_pdf.export_pdf(args.deck, args.output)
    report(args, {"pdf": str(path)}, str(path))
    return 0


def run_extract(args: argparse.Namespace) -> int:
    from academia.documents.slides import extract

    md = extract.transcribe(args.deck)
    if not args.output:
        report(args, {"markdown": md}, md.removesuffix("\n"))
        return 0
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8")
    report(args, {"output": str(out)}, str(out))
    return 0


def run_reword(args: argparse.Namespace) -> int:
    from academia.documents.slides import reword

    deck = reword.apply(args.markdown, args.source, args.output)
    report(args, {"deck": str(deck)}, str(deck))
    return 0
