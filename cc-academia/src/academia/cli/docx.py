"""``academia docx`` — the Word <-> Markdown round trip.

Markdown is the working copy, the ``.docx`` the delivery, PDF on demand only. Command bodies live in
``academia.documents.docx``; this module only parses arguments and reports paths.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
from pathlib import Path

from academia.cli.common import add_command, add_task, report
from academia.core import extras, paths
from academia.core.errors import UsageError


def register(sub) -> None:
    commands = add_task(
        sub,
        "docx",
        help="Word <-> Markdown round trip: extract, render (review mode by default), build, "
        "compare, pdf, words.",
    )

    def command(name: str, run, **kwargs) -> argparse.ArgumentParser:
        return add_command(commands, name, extras.requiring("docx", "academia docx", run), **kwargs)

    p = command(
        "extract",
        run_extract,
        help="Transcribe a .docx to anchored Markdown; stamps invisible ccxN bookmarks into the docx.",
    )
    p.add_argument("docx")
    p.add_argument("output", nargs="?", help="Markdown path (default: beside the docx).")

    p = command(
        "render",
        run_render,
        help="Patch edited Markdown back into its anchored template; changes are w:ins revisions.",
    )
    p.add_argument("markdown")
    p.add_argument("template")
    p.add_argument(
        "output", nargs="?", help="Default: <markdown dir>/out/<template stem>-<yyMMdd>.docx."
    )
    p.add_argument(
        "--author",
        help="Revision author shown in Word's Review pane (default: git config user.name).",
    )
    p.add_argument(
        "--revision-granularity",
        choices=("word", "block"),
        default="word",
        help="word: only changed words are revisions (default); "
        "block: a changed paragraph is deleted and re-inserted whole.",
    )
    p.add_argument(
        "--block-section",
        action="append",
        default=[],
        metavar="TITLE",
        help="Section (heading text, or the text of the paragraph that starts it; "
        "case-insensitive) whose changed paragraphs are block revisions whatever "
        "--revision-granularity says, e.g. References. Repeatable.",
    )
    p.add_argument(
        "--no-track-changes",
        action="store_true",
        help="Write a clean copy without revisions. Only when the user asks for one.",
    )

    p = command(
        "build",
        run_build,
        help="Render a structured content file (TOML: title, items) to a clean Word document.",
    )
    p.add_argument("content", help="Content data file (.toml) with title, items, kept_headings.")
    p.add_argument("out_dir")
    p.add_argument(
        "--baseline", help="Baseline .docx: also write a colour-coded review against it."
    )
    p.add_argument("--name", help="Output stem (default: the content file's stem).")
    p.add_argument("--label", default="baseline", help="Label shown in the review header.")
    p.add_argument(
        "--kept-above",
        type=float,
        help="Review: similarity above which an item counts as kept (default: build.KEPT_ABOVE).",
    )
    p.add_argument(
        "--edited-above",
        type=float,
        help="Review: similarity above which an item counts as edited, else new "
        "(default: build.EDITED_ABOVE).",
    )

    p = command(
        "compare",
        run_compare,
        help="Tracked-changes diff of two documents via Word's Compare engine (Windows).",
    )
    p.add_argument("original")
    p.add_argument("revised")
    p.add_argument("output")

    p = command(
        "pdf",
        run_pdf,
        help="Convert a .docx to PDF via Word (Windows, macOS) or LibreOffice. On demand only.",
    )
    p.add_argument("docx")
    p.add_argument("output", nargs="?", help="Default: beside the input.")

    p = add_command(
        commands,
        "words",
        run_words,
        help="Visible word count of a working-copy Markdown (anchors, markup and URLs excluded).",
    )
    p.add_argument("markdown")
    p.add_argument(
        "--limit",
        type=int,
        help="Refuse when the count exceeds this many words (e.g. 500 for a jobs.ac.uk advert).",
    )


def run_extract(args: argparse.Namespace) -> int:
    from academia.documents.docx import extract

    out = Path(args.output) if args.output else Path(args.docx).with_suffix(".md")
    text = extract.anchor_and_transcribe(args.docx)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    report(args, {"docx": args.docx, "markdown": str(out)}, f"transcribed: {args.docx} -> {out}")
    return 0


def git_user_name() -> str:
    """The configured git user.name, or "" when git or the setting is absent."""
    git = shutil.which("git")
    if git is None:
        return ""
    try:
        result = subprocess.run(
            [git, "config", "user.name"], capture_output=True, text=True, check=False
        )
    except OSError:
        return ""
    return result.stdout.strip()


def run_render(args: argparse.Namespace) -> int:
    from academia.documents.docx import render, revisions

    revision = None
    if not args.no_track_changes:
        author = args.author or git_user_name()
        if not author:
            raise UsageError(
                "render: no revision author",
                remedy='pass --author NAME, or set one with git config --global user.name "NAME"',
            )
        revision = revisions.Revision.now(
            author, args.revision_granularity, tuple(args.block_section)
        )
    out = args.output or paths.dated_output(args.markdown, args.template)
    path = render.render(args.markdown, args.template, out, revision)
    report(args, {"rendered": str(path)}, f"rendered: {path}")
    return 0


def run_build(args: argparse.Namespace) -> int:
    from academia.documents.docx import build

    content = build.load_content(args.content)
    name = args.name or Path(args.content).stem
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    clean = out_dir / f"{name}.docx"
    build.build_clean(content).save(clean)
    review = None
    if args.baseline:
        review = out_dir / f"{name}_review.docx"
        build.build_review(
            content,
            args.baseline,
            args.label,
            kept_above=build.KEPT_ABOVE if args.kept_above is None else args.kept_above,
            edited_above=build.EDITED_ABOVE if args.edited_above is None else args.edited_above,
        ).save(review)
    words = build.word_count(content)
    lines = [f"clean:  {clean}"]
    if review:
        lines.append(f"review: {review}")
    lines.append(f"word count (incl. table cells): {words}")
    payload = {"clean": str(clean), "review": str(review) if review else None, "words": words}
    report(args, payload, "\n".join(lines))
    return 0


def run_compare(args: argparse.Namespace) -> int:
    from academia.documents.docx import compare

    out = Path(args.output).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    path = compare.compare(Path(args.original).resolve(), Path(args.revised).resolve(), out)
    report(args, {"tracked": str(path)}, f"tracked: {path}")
    return 0


def run_pdf(args: argparse.Namespace) -> int:
    from academia.documents import office_pdf

    path = office_pdf.export_pdf(args.docx, args.output)
    report(args, {"pdf": str(path)}, f"pdf: {path}")
    return 0


def run_words(args: argparse.Namespace) -> int:
    from academia.documents.docx import words

    n = words.count(Path(args.markdown).read_text(encoding="utf-8"))
    if args.limit is not None and n > args.limit:
        raise UsageError(
            f"{n} words, over the limit of {args.limit}: {args.markdown}",
            remedy=f"cut {n - args.limit} word(s) from the Markdown and run `academia docx words` again",
        )
    limit = f" (limit {args.limit})" if args.limit is not None else ""
    report(args, {"markdown": args.markdown, "words": n, "limit": args.limit}, f"{n} words{limit}")
    return 0
