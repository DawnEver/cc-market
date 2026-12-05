"""``academia-write`` — the deterministic half of manuscript writing.

Resolve the knowledge sources a project names, lint its prose and tables, check its result numbers,
page budget and word count, and check figures. Manuscript files are LaTeX or Markdown
(``documents.source`` picks the parser by extension). Judgement (argument, moves, claim strength) is the
reviewer agent's job and has no command. Every check reads ``knowledge/`` through ``resolve``.
"""

from __future__ import annotations

import argparse
import importlib.util
import inspect
import json
import sys
from pathlib import Path

from academia.knowledge.resolve import Config


def _number(raw: str) -> float | int:
    v = float(raw)
    return int(v) if v.is_integer() else v


def _project(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--project",
        help="Project root (default: nearest dir with .academia/profile.tsv above the first file named, "
        "else above the working directory).",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="academia-write", description="Manuscript writing checks over the knowledge base."
    )
    from academia import __version__

    parser.add_argument("--version", action="version", version=f"cc-academia write {__version__}")
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser(
        "resolve", help="Merged knowledge configuration with provenance and jurisdiction errors."
    )
    _project(p)
    for kind in ("genre", "venue", "field", "preset"):
        p.add_argument(
            f"--{kind}",
            action="append",
            help=f"Add a {kind} source (repeatable); for manuscripts without a profile.",
        )
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--json", action="store_true", help="Effective configuration as JSON.")
    mode.add_argument(
        "--md", action="store_true", help="Rules, dimensions, criteria and templates as Markdown."
    )
    mode.add_argument("--criteria", action="store_true", help="Review criteria only, as Markdown.")
    mode.add_argument(
        "--task",
        choices=["write", "review"],
        help="Context index for an agent: one line per item to judge on --scope (write: rules "
        "not checked by lint; review: criteria of --angle), then the dimension values. "
        "Details: academia-write explain <id>.",
    )
    p.add_argument(
        "--scope",
        help="Manuscript part: with --task required (title, abstract, keywords, introduction, "
        "body, conclusion, summary, objectives, plan, bio, impact, caption, table, data-plot, schematic, multi-panel, review-comment); "
        "with --md keeps the rules applying to it.",
    )
    p.add_argument(
        "--applies",
        choices=["self", "peer"],
        help="With --criteria or --task review: who applies them.",
    )
    p.add_argument(
        "--angle",
        action="append",
        help="With --criteria or --task review: keep these angles (repeatable).",
    )

    p = sub.add_parser(
        "explain", help="Every field of one rule, criterion or dimension, with its effective value."
    )
    p.add_argument("id")
    _project(p)

    p = sub.add_parser("lint-prose", help="Data-driven prose checks; hits name their rule.")
    p.add_argument("files", nargs="*")
    _project(p)
    p.add_argument("--json", action="store_true")
    p.add_argument(
        "--min", default="warn", help="Lowest severity shown: error, warn or info (default warn)."
    )

    p = sub.add_parser(
        "lint-table", help="Table checks: full names, one quantity per cell, unit placement."
    )
    p.add_argument("files", nargs="*")
    _project(p)
    p.add_argument("--json", action="store_true")

    p = sub.add_parser(
        "check-data", help="Number registry: recompute numbers.tsv, find hand-typed numbers."
    )
    p.add_argument("files", nargs="*")
    _project(p)
    p.add_argument("--write", action="store_true", help="Write numbers.tex defining \\val{id}.")
    p.add_argument("--out", help="Target of --write (default <project>/numbers.tex).")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("page-budget", help="PDF page count against the venue page limit.")
    p.add_argument("pdf", nargs="?")
    _project(p)
    p.add_argument("--json", action="store_true")

    p = sub.add_parser(
        "word-count",
        help="Words per section and grand total, references excluded (texcount; a .md file is counted directly).",
    )
    p.add_argument(
        "root", nargs="?", default=".", help="Project dir, main.tex, or a .md manuscript."
    )
    p.add_argument("--target", type=_number, help="Word-count target for the progress line.")
    p.add_argument("--json", action="store_true")
    p.add_argument("--texcount", help='texcount command (default: $TEXCOUNT or "texcount").')

    p = sub.add_parser(
        "check-figure", help="Numeric figure checks on a figure built by a script function."
    )
    p.add_argument("script", help="Python file defining the figure function.")
    p.add_argument(
        "function", help="Function returning a matplotlib Figure (or drawing the current one)."
    )
    _project(p)
    p.add_argument("--baseline", help="Saved layout JSON (figure.save_baseline) to diff against.")
    p.add_argument(
        "--arg",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help="Keyword argument for the figure function (repeatable; values are strings).",
    )
    p.add_argument("--json", action="store_true")
    return parser


def _files_and_root(args: argparse.Namespace) -> tuple[list[Path], Path | None]:
    """Named files and the project root: --project, else the nearest profile above the first file."""
    from academia.documents.source import project_start
    from academia.knowledge.resolve import find_project

    files = [Path(f) for f in getattr(args, "files", [])]
    root = Path(args.project).resolve() if args.project else find_project(project_start(files))
    return files, root


def _config(root: Path | None) -> Config | None:
    """The resolved configuration, or None after printing its jurisdiction errors."""
    from academia.knowledge.resolve import resolve

    cfg = resolve(root)
    if cfg.errors:
        for e in cfg.errors:
            print(f"jurisdiction: {e}", file=sys.stderr)
        return None
    return cfg


def run_resolve(args: argparse.Namespace) -> int:
    """``academia-write resolve``."""
    from academia.knowledge.resolve import (
        INDEX_SCOPES,
        PROJECT_DIR,
        context_index,
        criteria_markdown,
        find_project,
        resolve,
        source_list,
        to_markdown,
    )

    extra = {k: getattr(args, k) or [] for k in ("genre", "venue", "field", "preset")}
    if args.project:
        root = Path(args.project).resolve()
        if not root.joinpath(*PROJECT_DIR, "profile.tsv").exists():
            print(
                f"resolve: {root} has no .academia/profile.tsv; create one (kind id value evidence) "
                "naming venues, fields and the preset",
                file=sys.stderr,
            )
            return 2
    else:
        root = find_project()
    cfg = resolve(root, extra=extra)
    if args.json:
        print(json.dumps(cfg.to_json(), indent=2, ensure_ascii=False))
    elif args.task:
        if not args.scope:
            print(
                f"resolve: --task needs --scope, one of {', '.join(INDEX_SCOPES)}", file=sys.stderr
            )
            return 2
        try:
            lines = context_index(cfg, args.task, args.scope, args.applies, args.angle)
        except ValueError as e:
            print(f"resolve: {e}", file=sys.stderr)
            return 2
        print(f"# {args.task} / {args.scope}; sources: {source_list(cfg)}; details: explain <id>")
        print("\n".join(lines))
    elif args.md:
        print(to_markdown(cfg, args.scope))
    elif args.criteria:
        print(criteria_markdown(cfg, args.applies, args.angle))
    else:
        print(f"project: {root or '(none: common only)'}")
        print(f"sources: {source_list(cfg)}")
        print(
            f"rules: {len(cfg.rules)}  criteria: {len(cfg.criteria)}  vocabulary: {len(cfg.vocabulary)}  templates: {len(cfg.templates)}"
        )
        for d in cfg.dimensions.values():
            print(
                f"  {d['id']} = {d['value']}  ({'default used' if d['default_used'] else d['source']})"
            )
    for e in cfg.errors:
        print(f"jurisdiction: {e}", file=sys.stderr)
    return 1 if cfg.errors else 0


def run_explain(args: argparse.Namespace) -> int:
    """``academia-write explain <id>``."""
    from academia.knowledge.resolve import explain, find_project, resolve

    root = Path(args.project).resolve() if args.project else find_project()
    cfg = resolve(root)
    try:
        print(explain(cfg, args.id))
    except KeyError as e:
        print(
            f"explain: {e.args[0]}; list ids with academia-write resolve --task write --scope <part>",
            file=sys.stderr,
        )
        return 2
    return 0


def run_lint_prose(args: argparse.Namespace) -> int:
    """``academia-write lint-prose``. Exit codes: 0 no hit at or above --min (default warn), 1 hits, 2 usage
    or jurisdiction error."""
    from academia.check import prose
    from academia.documents.source import manuscript
    from academia.knowledge.resolve import defaults_note, source_list

    if args.min not in prose.RANK:
        print("lint-prose: --min takes error, warn or info", file=sys.stderr)
        return 2
    files, root = _files_and_root(args)
    cfg = _config(root)
    if cfg is None:
        return 2
    files = files or manuscript(root or Path(".")).files
    if not files:
        print(
            "lint-prose: no manuscript files (.tex under Sections/ or the project root, else .md "
            "in the project root); name the files to lint",
            file=sys.stderr,
        )
        return 2
    res = prose.lint_files(cfg, files, args.min)
    hits, skipped = res["hits"], res["skipped"]
    if args.json:
        print(
            json.dumps(
                {
                    "project": str(root) if root else None,
                    "defaults": res["defaults"],
                    "skipped": skipped,
                    "hits": hits,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        print(
            f"sources: {source_list(cfg)}"
            + ("" if root else " (no .academia/profile.tsv found: common only)")
        )
        if note := defaults_note(set(res["defaults"])):
            print(note)
        for name, why in skipped.items():
            for rule_id, reason in why.items():
                print(f"{name}: skipped for {res['formats'][name]}: {rule_id} ({reason})")
        for h in hits:
            print(
                f"{h['file']}:{h['line']}  [{h['severity']} {h['rule']}] {h['message']}"
                + (f"\n    {h['text'][:160]}" if h["text"] else "")
            )
        n = {s: sum(1 for h in hits if h["severity"] == s) for s in prose.RANK}
        print(f"{len(hits)} hits ({n['error']} error, {n['warn']} warn, {n['info']} info)")
    return 1 if hits else 0


def run_lint_table(args: argparse.Namespace) -> int:
    """``academia-write lint-table``. Exit codes: 0 no hits, 1 hits, 2 usage or jurisdiction error."""
    from academia.check import table
    from academia.documents.source import manuscript
    from academia.knowledge.resolve import defaults_note

    files, root = _files_and_root(args)
    cfg = _config(root)
    if cfg is None:
        return 2
    res = table.lint_table_files(cfg, files or manuscript(root or Path(".")).files)
    hits = res["hits"]
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        if res["defaults"]:
            print(defaults_note(set(res["defaults"])))
        for h in hits:
            print(f"{h['file']}:{h['line']}  [{h['severity']} {h['rule']}] {h['message']}")
        print(f"{len(hits)} table hits")
    return 1 if hits else 0


def run_check_data(args: argparse.Namespace) -> int:
    """``academia-write check-data``. Exit codes: 0 registry consistent, 1 mismatch or hand-typed numbers,
    2 usage error."""
    from academia.check import numbers

    files, root = _files_and_root(args)
    try:
        if root is None:
            raise FileNotFoundError("no project")
        res = numbers.check_project(root, files)
    except FileNotFoundError:
        print(
            "check-data: no .academia/numbers.tsv; create it with columns id value unit expr source round (workflow data)",
            file=sys.stderr,
        )
        return 2
    results, typed = res["results"], res["handTyped"]
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        for r in results:
            head = f"{'ok   ' if r['ok'] else '[error data.registry]'} {r['id']} = {r['value']} {r['unit']}"
            print(
                head
                + (
                    f": {r['error']}"
                    if r.get("error")
                    else f"  (computed {numbers.to_precision(r['computed'])} -> {r['rounded']})"
                )
            )
        for h in typed:
            print(
                f'{h["file"]}:{h["line"]}  [error data.registry] "{h["text"]}" -> \\val{{{h["id"]}}}'
            )
    bad = [r for r in results if not r["ok"]]
    if args.write:
        if bad:
            print("check-data: registry has errors; numbers.tex not written", file=sys.stderr)
            return 1
        target = Path(args.out).resolve() if args.out else root / "numbers.tex"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(numbers.numbers_tex(results), encoding="utf-8")
        print(f"wrote {target}")
    return 1 if bad or typed else 0


def run_page_budget(args: argparse.Namespace) -> int:
    """``academia-write page-budget``. Exit codes: 0 within the limit (or no limit set) and fresh, 1 over the
    limit or stale, 2 usage error."""
    from academia.check import pages
    from academia.knowledge.resolve import defaults_note, find_project

    root = Path(args.project).resolve() if args.project else find_project()
    pdf = Path(args.pdf).resolve() if args.pdf else (root or Path(".")).resolve() / "main.pdf"
    if not pdf.exists():
        print(f"page-budget: {pdf} not found; compile first", file=sys.stderr)
        return 2
    cfg = _config(root)
    if cfg is None:
        return 2
    res = pages.page_budget(cfg, pdf)
    limit, count, stale = res["limit"], res["pages"], res["staleAgainst"]
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        refs = (
            f", references {'inside' if res['referencesInside'] == 'yes' else 'outside'} the limit"
            if limit != "none"
            else ""
        )
        print(f"{pdf}: {count} pages (PDF time {res['pdfTime']}); limit {limit}{refs}")
        if res["defaults"]:
            print(defaults_note(set(res["defaults"])))
        if res["over"]:
            print(
                f"[error document.page-limit] {count - int(limit)} page(s) over the limit: say so; "
                "compress only after the logic and data are final (document.compress-when-final)"
            )
        if stale:
            print(
                f"[error document.compile-read-pages] the PDF is older than {Path(stale).relative_to(pdf.parent)}: recompile"
            )
        print(
            "next: render every changed page to an image and read it (document.compile-read-pages)"
        )
        if res["referencesInside"] == "no" and limit != "none":
            print("note: references are outside the limit; the count above includes them")
    return 1 if res["over"] or stale else 0


def run_word_count(args: argparse.Namespace) -> int:
    """``academia-write word-count``. Exit codes: 0 ok, 1 texcount missing or failed, 2 usage or discovery
    error."""
    from academia.check import words
    from academia.core import environment

    command = args.texcount or environment.text("TEXCOUNT") or "texcount"
    try:
        res = words.count_words(args.root, command)
    except words.TexcountError as e:
        print(e, file=sys.stderr)
        return 1
    except (ValueError, OSError) as e:
        print(e, file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps({**res, "target": args.target}, indent=2))
    else:
        print(f"Counting {res['main']} in {res['root']}")
        print(words.format_table(res["sections"], res["total"]))
        if args.target is not None:
            print(words.target_line(res["total"], args.target))
    return 0


def run_check_figure(args: argparse.Namespace) -> int:
    """``academia-write check-figure``: build the figure, run figure.check_figure; exit 1 on any issue."""
    try:
        import matplotlib
    except ImportError:
        print(
            "check-figure: needs matplotlib; install the extra: uv sync --extra plot",
            file=sys.stderr,
        )
        return 2
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from academia import figure
    from academia.knowledge.resolve import find_project

    script = Path(args.script).resolve()
    if not script.exists():
        print(f"check-figure: {script} not found", file=sys.stderr)
        return 2
    spec = importlib.util.spec_from_file_location(script.stem, script)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(script.parent))
    spec.loader.exec_module(module)
    fn = getattr(module, args.function, None)
    if fn is None:
        print(f"check-figure: {script.name} defines no function {args.function}", file=sys.stderr)
        return 2
    kwargs = {}
    for a in args.arg:
        name, sep, value = a.partition("=")
        if not sep or not name:
            print(f'check-figure: --arg "{a}" must be name=value', file=sys.stderr)
            return 2
        kwargs[name] = value
    missing = [
        n
        for n, prm in inspect.signature(fn).parameters.items()
        if prm.default is prm.empty
        and prm.kind in (prm.POSITIONAL_OR_KEYWORD, prm.KEYWORD_ONLY)
        and n not in kwargs
    ]
    if missing:
        doors = " ".join(f"--arg {n}=<value>" for n in missing)
        print(
            f"check-figure: {args.function} needs argument {', '.join(missing)}; pass {doors}"
            " (the project's .academia/figures.tsv data column names the usual value)",
            file=sys.stderr,
        )
        return 2
    fig = fn(**kwargs) or plt.gcf()
    root = Path(args.project).resolve() if args.project else find_project(script.parent)
    font = figure.load_dimensions(root)["figure.font-size-pt"]
    issues = figure.check_figure(fig, font_size=font, baseline=args.baseline)
    if args.json:
        print(json.dumps({"figure": f"{script.name}:{args.function}", "issues": issues}, indent=2))
    else:
        for i in issues:
            print(f"[{i['check']} {i['rule']}] {i['message']}")
        print(f"{len(issues)} figure issues ({script.name}:{args.function}, {font} pt)")
    return 1 if issues else 0


def handlers() -> dict:
    return {
        "resolve": run_resolve,
        "explain": run_explain,
        "lint-prose": run_lint_prose,
        "lint-table": run_lint_table,
        "check-data": run_check_data,
        "page-budget": run_page_budget,
        "word-count": run_word_count,
        "check-figure": run_check_figure,
    }
