"""Number registry. Reads ``<project>/.academia/numbers.tsv`` (id value unit expr source round), evaluates
each expression over its CSV source (path relative to the project root; a name ``run.column`` reads the row
whose first column is ``run``), compares the rounded result with the registered value, and with --write
emits numbers.tex defining ``\\val{id}``. It also reports numbers typed by hand in the prose that equal a
registry value (data.registry).

Command: ``academia write check-data`` (cli/write.py).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from academia.core.errors import UsageError
from academia.documents.source import manuscript, parse
from academia.documents.tex import strip_code
from academia.knowledge.resolve import PROJECT_DIR, read_tsv

CHECKS = ["number-registry"]


def _split_csv(line: str) -> list[str]:
    out, cur, q, i = [], "", False, 0
    while i < len(line):
        c = line[i]
        if q:
            if c == '"' and i + 1 < len(line) and line[i + 1] == '"':
                cur += '"'
                i += 1
            elif c == '"':
                q = False
            else:
                cur += c
        elif c == '"':
            q = True
        elif c == ",":
            out.append(cur)
            cur = ""
        else:
            cur += c
        i += 1
    out.append(cur)
    return out


def read_csv(file: Path | str) -> dict:
    """Minimal CSV reader (quoted fields supported): {header, rows: {key: {col: value}}}."""
    lines = [ln for ln in re.split(r"\r?\n", Path(file).read_text(encoding="utf-8")) if ln]
    header = [h.strip() for h in _split_csv(lines[0])]
    rows = {}
    for line in lines[1:]:
        c = _split_csv(line)
        rows[c[0].strip()] = {h: (c[i] if i < len(c) else "").strip() for i, h in enumerate(header)}
    return {"header": header, "rows": rows}


_TOKEN = re.compile(
    r"\d+(?:\.\d+)?(?:e[-+]?\d+)?|[A-Za-z_][\w-]*\.[A-Za-z_]\w*|[-+*/()]|\S", re.ASCII
)


def evaluate(expr: str, lookup: Callable[[str], float]) -> float:
    """Arithmetic over ``lookup(name)``: numbers, run.column names, + - * / and parentheses."""
    toks = _TOKEN.findall(expr)
    pos = [0]

    def peek() -> str | None:
        return toks[pos[0]] if pos[0] < len(toks) else None

    def take(t: str) -> None:
        if peek() != t:
            raise ValueError(f'expected "{t}" at token {pos[0] + 1} of "{expr}"')
        pos[0] += 1

    def atom() -> float:
        t = peek()
        pos[0] += 1
        if t is None:
            raise ValueError(f'unexpected end of "{expr}"')
        if t == "(":
            v = total()
            take(")")
            return v
        if t == "-":
            return -atom()
        if t == "+":
            return atom()
        if t[0].isdigit():
            return float(t)
        if re.match(r"[A-Za-z_]", t):
            return lookup(t)
        raise ValueError(f'unexpected "{t}" in "{expr}"')

    def product() -> float:
        v = atom()
        while peek() in ("*", "/"):
            op = toks[pos[0]]
            pos[0] += 1
            r = atom()
            v = v * r if op == "*" else v / r
        return v

    def total() -> float:
        v = product()
        while peek() in ("+", "-"):
            op = toks[pos[0]]
            pos[0] += 1
            r = product()
            v = v + r if op == "+" else v - r
        return v

    v = total()
    if pos[0] != len(toks):
        raise ValueError(f'trailing "{" ".join(toks[pos[0] :])}" in "{expr}"')
    return v


def to_fixed(x: float, digits: int) -> str:
    """JavaScript ``Number.prototype.toFixed``: round half away from zero on the binary value."""
    q = Decimal(1).scaleb(-digits)
    d = Decimal(x).quantize(q, rounding=ROUND_HALF_UP)
    return f"{d:.{digits}f}"


def to_precision(x: float, digits: int = 6) -> str:
    """JavaScript ``Number.prototype.toPrecision`` (fixed notation for exponents -6..digits-1)."""
    if x == 0:
        return f"{0:.{digits - 1}f}"
    e = int(f"{x:.{digits - 1}e}".split("e")[1])
    if -6 <= e < digits:
        return f"{x:.{max(digits - 1 - e, 0)}f}"
    mant, exp = f"{x:.{digits - 1}e}".split("e")
    return f"{mant}e{'+' if int(exp) >= 0 else '-'}{abs(int(exp))}"


UNIT_TEX = {"%": "\\%", "deg": "$^\\circ$"}


def tex_value(value: str, unit: str) -> str:
    """LaTeX text of a value with its unit: thin space except for degrees."""
    if not unit:
        return value
    if unit == "deg":
        return f"{value}{UNIT_TEX['deg']}"
    return f"{value}\\,{UNIT_TEX.get(unit, unit)}"


def check_registry(root: Path | str) -> list[dict]:
    """Check a project's registry: [{id, value, computed, rounded, ok, error}]."""
    root = Path(root)
    rows, errors = read_tsv(root.joinpath(*PROJECT_DIR, "numbers.tsv"), None, root)
    if errors:
        raise UsageError(
            "malformed .academia/numbers.tsv: " + "; ".join(errors),
            remedy="fix the rows named above (columns id value unit expr source round)",
        )
    cache: dict[Path, dict] = {}
    out = []
    for r in rows:
        try:
            src = (root / r["source"]).resolve()
            if src not in cache:
                cache[src] = read_csv(src)
            csv = cache[src]

            def lookup(name: str, csv: dict = csv, r: dict = r) -> float:
                run, col = name.split(".", 1)
                row = csv["rows"].get(run)
                if row is None:
                    raise ValueError(f'no row "{run}" in {r["source"]}')
                if col not in row:
                    raise ValueError(f'no column "{col}" in {r["source"]}')
                try:
                    return float(row[col])
                except ValueError:
                    raise ValueError(f'{name} = "{row[col]}" is not a number') from None

            computed = evaluate(r["expr"], lookup)
            rounded = to_fixed(computed, int(r.get("round") or 0))
            out.append({**r, "computed": computed, "rounded": rounded, "ok": rounded == r["value"]})
        except (OSError, ValueError, ZeroDivisionError) as e:
            out.append({**r, "ok": False, "error": str(e)})
    return out


def numbers_tex(results: list[dict]) -> str:
    """numbers.tex content defining ``\\val{id}``."""
    lines = [
        "% Generated by cc-academia `academia write check-data --write` from .academia/numbers.tsv; do not edit.",
        "% Use \\val{id} in the text.",
        "\\makeatletter",
        "\\newcommand{\\val}[1]{\\@ifundefined{ccval@#1}{\\textbf{??#1??}\\PackageWarning{numbers}{unknown number id #1}}{\\@nameuse{ccval@#1}}}",
    ]
    lines += [
        f"\\@namedef{{ccval@{r['id']}}}{{{tex_value(r['value'], r['unit'])}}}" for r in results
    ]
    lines.append("\\makeatother")
    return "\n".join(lines) + "\n"


def hand_typed(src: str, results: list[dict], file: str | Path) -> list[dict]:
    """Hand-typed numbers in the prose lines of ``file`` (parsed by its extension) equal to a registry
    value: [{line, id, text}]."""
    out = []
    for tl in parse(src, file).lines:
        t = strip_code(tl["s"])
        for r in results:
            unit = (
                "\\\\%"
                if r["unit"] == "%"
                else "\\$\\^\\\\circ\\$"
                if r["unit"] == "deg"
                else re.escape(r["unit"])
            )
            m = re.search(
                rf"(?<![\d.]){r['value'].replace('.', chr(92) + '.', 1)}\s*(\\,|~|\s)?\s*{unit}(?![A-Za-z])",
                t,
                re.ASCII,
            )
            if m:
                out.append({"line": tl["line"], "id": r["id"], "text": m.group(0)})
    return out


def check_project(root: Path, files: list[Path]) -> dict:
    """Check a project's number registry and the given manuscript files (default: the project's own):
    {results, handTyped}. Raises FileNotFoundError when the project has no registry."""
    registry = root.joinpath(*PROJECT_DIR, "numbers.tsv")
    if not registry.exists():
        raise FileNotFoundError(
            f"no {registry}; create .academia/numbers.tsv with columns id value unit expr source "
            "round (workflow data)"
        )
    results = check_registry(root)
    typed = [
        {"file": f.name, **h}
        for f in files or manuscript(root).files
        for h in hand_typed(f.read_text(encoding="utf-8"), results, f)
    ]
    return {"results": results, "handTyped": typed}
