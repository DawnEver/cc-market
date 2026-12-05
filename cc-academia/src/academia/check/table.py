"""Table checks from the effective configuration: abbreviated names (table vocabulary), slash-joined
quantities, units in value cells, unit bracket style (dimension table.unit-brackets). A cell starting with
a number is a value cell; any other non-empty cell is a name cell (tables may hold several name-value pairs
per row).

Command: ``academia write lint-table`` (cli/write.py).
"""

from __future__ import annotations

import re
from pathlib import Path

from academia.documents.source import parse
from academia.documents.tex import words
from academia.knowledge.load import compile_term
from academia.knowledge.resolve import Config, dim

CHECKS = ["table-abbreviation", "table-slash", "table-unit"]


def lint_tables(src: str, file: str, cfg: Config, used: set[str] | None = None) -> list[dict]:
    """Hits for one file's source against a resolved configuration."""
    used = set() if used is None else used
    hits: list[dict] = []

    def add(line: int, rule: str, message: str, text: str) -> None:
        hits.append(
            {
                "file": file,
                "line": line,
                "rule": rule,
                "severity": "error",
                "message": message,
                "text": text,
            }
        )

    abbrev = [
        {**v, "re": compile_term(v["term"])} for v in cfg.vocabulary if v["content"] == "table"
    ]
    unit_alt = "|".join(
        sorted((re.escape(u["latex"]) for u in cfg.data["units"]), key=len, reverse=True)
    )
    slash_units = [u["latex"] for u in cfg.data["units"] if "/" in u["unit"]]
    brackets = dim(cfg, "table.unit-brackets", used)
    wrong = re.compile(
        rf"\(({unit_alt})\)" if brackets == "brackets" else rf"\[({unit_alt})\]", re.A
    )
    value_unit = re.compile(rf"^[-+]?\d[\d.,]*\s*(\\,|~|\s)?\s*({unit_alt})\s*$", re.A)
    slash_re = re.compile("|".join(re.escape(u) for u in dict.fromkeys(slash_units)) or "$^")

    def is_value(c: str) -> bool:
        return re.match(r"^[-+]?\d", c, re.A) is not None

    for row in parse(src, file).tables:
        line, cells = row["line"], row["cells"]
        for name in (c for c in cells if c and not is_value(c)):
            name_text = words(name)
            for v in abbrev:
                m = v["re"].search(name_text)
                if m:
                    add(
                        line,
                        "table.full-names",
                        f'"{m.group(0)}" -> {v["replace"]} (name in full)',
                        name,
                    )
            if wrong.search(name):
                add(
                    line,
                    "table.unit",
                    f'"{name}": units in {brackets} brackets (table.unit-brackets = {brackets})',
                    name,
                )
        for c in cells:
            bare = slash_re.sub(" ", c)
            if re.search(r"\s/\s|[A-Za-z0-9]/[A-Za-z]", bare):
                add(
                    line,
                    "table.one-quantity-per-cell",
                    f'"{c}": one quantity per cell, no slash',
                    c,
                )
        for c in (c for c in cells if is_value(c)):
            if value_unit.search(c.strip()):
                add(
                    line,
                    "table.unit",
                    f'"{c}": unit belongs after the name in {brackets} brackets; the value cell holds a bare number',
                    c,
                )
    return hits


def lint_table_files(cfg: Config, files: list[Path]) -> dict:
    """Table checks over manuscript files: {defaults, hits}."""
    used: set[str] = set()
    hits = [h for f in files for h in lint_tables(f.read_text(encoding="utf-8"), f.name, cfg, used)]
    return {"defaults": sorted(used), "hits": hits}
