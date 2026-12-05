"""The workbook the editor is handed — the one deliverable of a discovery run.

Everything else a run writes is working material: CSVs shaped for an audit
trail, dossiers, a reading list. They stay in ``5-shortlist/`` for anyone who
wants to disagree with a verdict. What leaves the workspace is one file, named
after the case and sitting beside the manuscript it is about.

The audit CSV behind it is one row per candidate and one column per filter
*input*: the right shape for a trail, the wrong shape for a reader who does not
already know the pipeline. Out of sixty-odd columns only eight are conclusions;
the rest are the arithmetic behind them. So the workbook splits into three
layers:

* ``decision`` — what an editor actually filters on: one verdict per dimension,
  a single ``blocking_reason``, the contact details and a link to the person.
  Opens first.
* ``audit``    — every input, ``filter_`` prefixes dropped and the constant
  thresholds moved into the glossary, so what is left varies per person.
* ``columns``  — how to read the thing, then a line per column.

Two sheets follow the audit when their CSVs sit beside it: ``reviewer list``
(this manuscript's invitations, from an imported editorial page) and
``works`` (each candidate's closest works, and the Reviewer Locator's).

``academia referee report`` writes it. To rebuild one by hand from a CSV that is already
on disk:

    uv run python -m academia.referee.workbook         <workspace>/ongoing/<slug>/5-shortlist/invitation-list-audit.csv

Nothing in this file is confidential: it reads whatever CSV it is handed and
never touches the manuscript.
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from academia.referee.invitation_list import THRESHOLD_SUFFIXES
from academia.referee.workbook_columns import (
    BLOCKING_REASONS,
    COUNTRY_NAMES,
    DECISION_COLUMNS,
    DROP,
    EXCLUDING_VERDICTS,
    GLOSSARY,
    HOW_TO_READ,
    LINK_COLUMNS,
    MEASURES,
    RENAME,
    RULE_MEASURES,
    SHEET_GLOSSARY,
    THRESHOLD_NUMBERS,
    THRESHOLDS,
    VERDICT_STYLE,
    VERDICT_TEXT,
    VERDICTS_IN_ORDER,
    WHITE_COLUMNS,
    WIDE_COLUMNS,
    cast,
    dimension_of,
    label_of,
    missing_thresholds,
    readable,
    seniority_band,
)


def _style_header(ws, header: list[str]) -> None:
    grey = PatternFill("solid", fgColor="D9D9D9")
    rule = Side(style="medium", color="8C97A3")
    thin = Side(style="thin", color="9AA5B1")
    previous = None
    for column, name in enumerate(header, start=1):
        cell = ws.cell(row=1, column=column)
        cell.value = label_of(name)
        cell.font = Font(bold=True, size=9)
        cell.alignment = Alignment(vertical="top", wrap_text=True)
        if name not in WHITE_COLUMNS:
            cell.fill = grey
        label = dimension_of(name)
        starts_block = previous is not None and label != previous
        cell.border = Border(bottom=thin, left=rule if starts_block else None)
        if starts_block:
            # The rule runs the full height so the blocks stay legible when the
            # header scrolls out of sight.
            for below in ws[get_column_letter(column)][1:]:
                below.border = Border(left=rule)
        previous = label


PASS_FONT = Font(color="0B6B2E", bold=True)
FAIL_FONT = Font(color="9C0006", bold=True)


def _floor_of(name: str) -> float | None:
    for column, threshold in MEASURES:
        if column == name:
            try:
                return float(THRESHOLD_NUMBERS[threshold])
            except (KeyError, ValueError):
                return None
    return None


def _style_body(ws, header: list[str], verdicts: list[list[str | None]]) -> None:
    floors = [_floor_of(name) for name in header]
    for index, row in enumerate(ws.iter_rows(min_row=2)):
        for position, cell in enumerate(row):
            verdict = verdicts[index][position]
            style = (
                VERDICT_STYLE.get(verdict or cell.value)
                if isinstance(verdict or cell.value, str)
                else None
            )
            if style:
                fill, colour = style
                cell.fill = PatternFill("solid", fgColor=fill)
                cell.font = Font(color=colour, bold=True)
            elif cell.value is True:
                cell.font = PASS_FONT
            elif cell.value is False:
                cell.font = FAIL_FONT
            elif floors[position] is not None and isinstance(cell.value, (int, float)):
                cell.font = PASS_FONT if cell.value >= floors[position] else FAIL_FONT


LINK_FONT = Font(color="0563C1", underline="single")


def _style_links(ws, header: list[str]) -> None:
    """Make the URL columns clickable, and only where there is a URL.

    A cell holding the word for "nothing found" must not become a hyperlink to
    it, so the test is the value itself rather than the column.
    """
    for column in LINK_COLUMNS:
        if column not in header:
            continue
        letter = get_column_letter(header.index(column) + 1)
        for cell in ws[letter][1:]:
            target = str(cell.value or "")
            if not target.startswith(("http://", "https://")):
                continue
            cell.hyperlink = target
            cell.font = LINK_FONT


def _finish(
    ws,
    header: list[str],
    body: list[list],
    verdicts: list[list[str | None]],
    *,
    freeze: str,
    wide: tuple[str, ...],
) -> None:
    _style_header(ws, header)
    _style_body(ws, header, verdicts)
    _style_links(ws, header)
    ws.freeze_panes = freeze
    ws.auto_filter.ref = ws.dimensions
    ws.row_dimensions[1].height = 58
    for column, name in enumerate(header, start=1):
        letter = get_column_letter(column)
        if name in wide:
            ws.column_dimensions[letter].width = 60
            for cell in ws[letter][1:]:
                cell.alignment = Alignment(vertical="top", wrap_text=True)
            continue
        # The heading wraps, so it does not get a vote on the width: sizing to a
        # sixty-character rule sentence would push every neighbour off-screen.
        # The data decides, within a range narrow enough to keep the dimensions
        # readable side by side.
        widest = max([len(str(r[column - 1])) for r in body] or [0])
        # A URL truncated to 24 characters is unreadable even when it is still
        # clickable, so the link column gets its own ceiling.
        ceiling = 44 if name in LINK_COLUMNS else 24
        ws.column_dimensions[letter].width = min(max(widest + 2, 8), ceiling)


def journal_of(src: Path) -> str:
    """The journal slug this case was scored under, from its own profile.

    Read from the derived profile the pipeline writes, not from the manuscript:
    one key, and nothing else in that file is touched. A workspace laid out some
    other way simply yields no slug, and the caller falls back.
    """
    for directory in src.parents:
        profile = directory / "1-manuscript" / "paper_profile.json"
        if profile.exists():
            try:
                return str(json.loads(profile.read_text(encoding="utf-8")).get("journal") or "")
            except (OSError, ValueError):
                return ""
    return ""


def restricted_countries(src: Path, journal: str) -> frozenset[str]:
    """The journal's restricted-country list, straight from the policy.

    Duplicating the list here would mean a workbook could go on naming countries
    a journal had stopped restricting. When the policy cannot be read at all —
    the library is not importable, or the slug is unknown — say so rather than
    guess a list.
    """
    slug = journal or journal_of(src)
    if not slug:
        return frozenset()
    try:
        from academia.referee.policy import load_policy
    except ImportError:  # pragma: no cover - only when run outside the project
        return frozenset()
    return load_policy(slug).constraint("restricted_country").upper_set("countries")


def describe_countries(codes: frozenset[str]) -> str:
    if not codes:
        return "a restricted country"
    named = sorted(f"{COUNTRY_NAMES.get(code, code)} ({code})" for code in codes)
    return " or ".join(named)


def build(src: Path, dst: Path, journal: str = "") -> tuple[int, int, int]:
    # The threshold tables are read out of the CSV, so they belong to one build.
    # Cleared here rather than at import, so building twice in one process
    # cannot quote the first run's policy in the second run's headings.
    THRESHOLDS.clear()
    THRESHOLD_NUMBERS.clear()
    with src.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.reader(handle))
    raw_header, raw_body = rows[0], rows[1:]

    header, body_columns = [], []
    for index, name in enumerate(raw_header):
        if name in DROP:
            continue
        clean = RENAME.get(name, name.removeprefix("filter_"))
        header.append(clean)
        body_columns.append([row[index] for row in raw_body])

    # A threshold that is identical for everybody belongs in the glossary:
    # sixty columns is already too many to scan, and a column that never
    # varies cannot filter.
    constants: list[tuple[str, str]] = []
    keep = []
    for position, name in enumerate(header):
        values = set(body_columns[position])
        if name.endswith(THRESHOLD_SUFFIXES) and len(values) == 1:
            value = values.pop()
            constants.append((name, value))
            THRESHOLDS[name] = readable(name, value)
            THRESHOLD_NUMBERS[name] = value
            continue
        keep.append(position)
    header = [header[i] for i in keep]
    body_columns = [body_columns[i] for i in keep]
    body = [[cast(column[row]) for column in body_columns] for row in range(len(raw_body))]

    # blocking_reason: the first dimension that actually excluded this person.
    verdict_at = {name: header.index(name) for name in VERDICTS_IN_ORDER if name in header}
    reasons = []
    for row in body:
        reasons.append(
            next(
                (
                    BLOCKING_REASONS[name]
                    for name, at in verdict_at.items()
                    if row[at] in EXCLUDING_VERDICTS
                ),
                None,
            )
            if verdict_at
            else None
        )
    at = header.index("recommend_for_reviewer") + 1 if "recommend_for_reviewer" in header else 0
    header.insert(at, "blocking_reason")
    for row, reason in zip(body, reasons, strict=True):
        row.insert(at, reason)

    # Verdicts move into plain words before anything is styled or written.
    for row in body:
        for position, value in enumerate(row):
            if isinstance(value, str) and value in VERDICT_TEXT:
                row[position] = VERDICT_TEXT[value]

    # A rule that measures something shows the measurement. The verdict it
    # replaces is kept alongside so the cell can still be coloured by it.
    verdicts: list[list[str | None]] = [[None] * len(header) for _ in body]
    for rule, measure in RULE_MEASURES.items():
        if rule not in header or measure not in header:
            continue
        rule_at, measure_at = header.index(rule), header.index(measure)
        for row, shadow in zip(body, verdicts, strict=True):
            if row[measure_at] is None:
                continue  # nothing measured — the word is all there is to say
            shadow[rule_at] = row[rule_at]
            row[rule_at] = row[measure_at]

    # The restricted list is policy, not something this script gets to know. Name
    # it from the journal's own configuration, and cross-check the CSV against it
    # so a policy that has moved on cannot leave a workbook claiming the old rule.
    if "seniority_minimum" in THRESHOLDS or "seniority_maximum" in THRESHOLDS:
        THRESHOLDS["seniority_band"] = seniority_band(
            THRESHOLDS.get("seniority_minimum", "0"), THRESHOLDS.get("seniority_maximum", "0")
        )

    restricted = restricted_countries(src, journal)
    # Spelled out for the heading. The CSV states the list too, as the codes the
    # run applied, and that is what the cross-check below reads — this is the
    # display form only.
    THRESHOLDS["restricted_country_countries"] = describe_countries(restricted)
    if restricted and "restricted_country" in header:
        # Read off the verdict rather than a separate boolean: the verdict is
        # the thing the workbook shows, so it is the thing that has to agree
        # with the policy. A run whose policy has since changed produces a file
        # that would state the old rule under the new heading, and refusing it
        # is better than publishing it.
        verdict = header.index("restricted_country")
        country = header.index("current_country")
        failed = {row[country] for row in body if row[verdict] == VERDICT_TEXT["FILTERED"]}
        listed = {row[country] for row in body if row[country] in restricted}
        if disagreement := failed.symmetric_difference(listed):
            raise SystemExit(
                "the CSV's restricted-country outcome disagrees with the policy on: "
                + ", ".join(sorted(disagreement))
            )

    if missing := missing_thresholds(header):
        raise SystemExit(
            "the CSV supplies no constant value for: "
            + ", ".join(missing)
            + " — a heading needs them to state its rule"
        )

    wb = Workbook()

    decision = wb.active
    decision.title = "decision"
    picked = [header.index(name) for name in DECISION_COLUMNS if name in header]
    decision_header = [header[i] for i in picked]
    decision_body = [[row[i] for i in picked] for row in body]
    decision_verdicts = [[shadow[i] for i in picked] for shadow in verdicts]
    decision.append(decision_header)
    for row in decision_body:
        decision.append(row)
    _finish(
        decision, decision_header, decision_body, decision_verdicts, freeze="A2", wide=WIDE_COLUMNS
    )

    audit = wb.create_sheet("audit")
    audit.append(header)
    for row in body:
        audit.append(row)
    _finish(audit, header, body, verdicts, freeze="A2", wide=WIDE_COLUMNS)

    extra = _extra_sheets(wb, src.parent)

    glossary = wb.create_sheet("columns")
    for title, text in HOW_TO_READ:
        glossary.append([title, "", text])
        glossary.cell(row=glossary.max_row, column=1).font = Font(bold=True)
    glossary.append(["dimension", "column", "meaning"])
    for cell in glossary[glossary.max_row]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="D9D9D9")
    for name in header:
        glossary.append([dimension_of(name), label_of(name), GLOSSARY.get(name, "(undocumented)")])
    for sheet in extra:
        glossary.append([])
        glossary.append([f"{sheet} sheet", "", ""])
        glossary.cell(row=glossary.max_row, column=1).font = Font(bold=True)
        for name, text in SHEET_GLOSSARY[sheet].items():
            glossary.append([sheet, name, text])
    if constants:
        glossary.append([])
        glossary.append(
            ["thresholds", "", "Same for every candidate this run, so not shown as columns."]
        )
        glossary.cell(row=glossary.max_row, column=1).font = Font(bold=True)
        for name, value in constants:
            glossary.append([dimension_of(name), label_of(name), f"= {value}"])
    for column, width in (("A", 24), ("B", 56), ("C", 100)):
        glossary.column_dimensions[column].width = width
    for row in glossary.iter_rows(min_row=1):
        row[2].alignment = Alignment(vertical="top", wrap_text=True)

    wb.active = 0
    wb.save(dst)
    return len(body), len(decision_header), len(header)


def _read(path: Path) -> tuple[list[str], list[list]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.reader(handle))
    if not rows:
        return [], []
    return rows[0], [[cast(value) for value in row] for row in rows[1:]]


def _plain_sheet(ws, header: list[str], body: list[list]) -> None:
    ws.append(header)
    for row in body:
        ws.append(row)
    _finish(ws, header, body, [[None] * len(header) for _ in body], freeze="A2", wide=WIDE_COLUMNS)
    # Plain headings: these sheets are lists, and the decision sheet's labels
    # (written for its own columns) would misname theirs.
    for cell, name in zip(ws[1], header, strict=True):
        cell.value = name.replace("_", " ").capitalize()


def _extra_sheets(wb, directory: Path) -> list[str]:
    """The reviewer list and the works, when their CSVs sit beside the audit."""
    made = []
    editorial = directory / "editorial-reviewers.csv"
    if editorial.exists():
        ws = wb.create_sheet("reviewer list")
        header, body = _read(editorial)
        _plain_sheet(ws, header, body)
        summary = directory / "editorial-summary.csv"
        if summary.exists():
            _, items = _read(summary)
            ws.append([])
            for item in items:
                ws.append(item)
                ws.cell(row=ws.max_row, column=1).font = Font(bold=True)
        made.append("reviewer list")
    works = directory / "works.csv"
    if works.exists():
        header, body = _read(works)
        if body:
            _plain_sheet(wb.create_sheet("works"), header, body)
            made.append("works")
    return made


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("csv", type=Path, help="a 5-shortlist/invitation-list-audit.csv")
    parser.add_argument(
        "--journal",
        default="",
        help="journal slug for the policy behind the run; read from the case profile when omitted",
    )
    args = parser.parse_args(argv)
    dst = args.csv.with_suffix(".xlsx")
    rows, decision, audit = build(args.csv, dst, args.journal)
    print(f"{dst}: {rows} rows — decision {decision} columns, audit {audit} columns")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
