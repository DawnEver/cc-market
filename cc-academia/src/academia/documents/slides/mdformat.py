"""The slides transcript grammar, both directions: ``render`` writes what ``extract`` shows and ``parse``
reads what ``reword`` applies, so the two can never disagree.

A transcript is a source comment, then per slide a ``## Slide <n> · <layout>`` heading and its blocks; each
block is an anchor ``<!-- s<slide_id>/<shape_id|notes> -->`` followed by its text. A text line that would
read as structure (``## Slide``, ``<!--``, a leading backslash) is escaped with a leading backslash. A table
block is a Markdown table; ``|`` in a cell is ``\\|`` and a line break ``<p>``.
"""

import re

SOURCE = "<!-- academia-slides source: {name} -->"
_SOURCE_PREFIX = "<!-- academia-slides source:"
_ANCHOR = re.compile(r"^<!-- s(\d+)/(\d+|notes) -->$")
_HEADING = re.compile(r"^## Slide \d+")
_NEEDS_ESCAPE = re.compile(r"^(## Slide|<!--|\\)")


def anchor(slide_id, shape_id):
    """The anchor line of a block; ``shape_id`` is a shape id or ``"notes"``."""
    return f"<!-- s{slide_id}/{shape_id} -->"


def escape_lines(text):
    return "\n".join("\\" + ln if _NEEDS_ESCAPE.match(ln) else ln for ln in text.split("\n"))


def _cell(value):
    return value.replace("|", "\\|").replace("\n", "<p>")


def table_md(rows):
    """Rows of cell strings -> a Markdown table (first row the header)."""
    lines = ["| " + " | ".join(_cell(c) for c in rows[0]) + " |", "|" + "---|" * len(rows[0])]
    lines += ["| " + " | ".join(_cell(c) for c in row) + " |" for row in rows[1:]]
    return "\n".join(lines)


def render(source_name, slides):
    """``slides`` = [(number, layout name, [((slide_id, shape_id|"notes"), body)])] -> the transcript.
    ``body`` is a shape's text, or a table's rows (a list of cell-string lists)."""
    out = [SOURCE.format(name=source_name)]
    for number, layout, blocks in slides:
        out += ["", f"## Slide {number} · {layout}"]
        for (sid, shid), body in blocks:
            text = table_md(body) if isinstance(body, list) else escape_lines(body)
            out += ["", anchor(sid, shid), text]
    return "\n".join(out) + "\n"


def parse(md):
    """The transcript -> ([(slide_id, shape_id|"notes", text)], stray non-empty lines outside any anchor)."""
    blocks, stray, current = [], [], None
    for line in md.split("\n"):
        m = _ANCHOR.match(line)
        if m:
            current = [int(m.group(1)), m.group(2), []]
            blocks.append(current)
        elif _HEADING.match(line) or line.startswith(_SOURCE_PREFIX):
            current = None
        elif current is not None:
            current[2].append(line[1:] if line.startswith("\\") else line)
        elif line.strip():
            stray.append(line)
    parsed = []
    for sid, shid, lines in blocks:
        while lines and not lines[-1].strip():
            lines.pop()
        parsed.append((sid, shid if shid == "notes" else int(shid), "\n".join(lines)))
    return parsed, stray


def _split_row(line):
    cells = re.split(r"(?<!\\)\|", line.strip())[1:-1]
    return [c.strip().replace("\\|", "|").replace("<p>", "\n") for c in cells]


def parse_table(text):
    """A ``table_md`` block -> rows of cell strings (the header rule dropped)."""
    rows = [_split_row(line) for line in text.split("\n") if line.strip().startswith("|")]
    return [r for i, r in enumerate(rows) if not (i == 1 and all(set(c) <= set("-: ") for c in r))]
