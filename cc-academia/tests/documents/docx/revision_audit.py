"""Revision audit: per revised paragraph, how much of it the tracked changes touch.

`python tests/documents/docx/revision_audit.py out.docx [--min-ratio 0.5]` lists every paragraph with a
w:ins / w:del, its revised characters (inserted plus deleted text), its characters (accepted
text) and their ratio, largest first. A word-level render that deletes and re-inserts whole runs
shows up as ratios near 2.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass

from docx import Document
from docx.oxml.ns import qn


@dataclass
class Revised:
    index: int
    revised: int
    chars: int
    elements: int
    text: str

    @property
    def ratio(self) -> float:
        return self.revised / max(self.chars, 1)


def _marks(p):
    return [e for e in p.iter(qn("w:ins"), qn("w:del")) if e.getparent().tag != qn("w:rPr")]


def audit(path) -> list[Revised]:
    """Every paragraph of `path` carrying run-level revisions, in document order."""
    out = []
    for k, p in enumerate(Document(path).element.body.iter(qn("w:p"))):
        marks = _marks(p)
        if not marks:
            continue
        inserted = sum(
            len(t.text or "") for m in marks if m.tag == qn("w:ins") for t in m.iter(qn("w:t"))
        )
        deleted = sum(len(t.text or "") for m in marks for t in m.iter(qn("w:delText")))
        accepted = "".join(
            t.text or ""
            for t in p.iter(qn("w:t"))
            if not any(a.tag == qn("w:del") for a in t.iterancestors())
        )
        out.append(Revised(k, inserted + deleted, len(accepted), len(marks), accepted))
    return out


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("docx")
    ap.add_argument("--min-ratio", type=float, default=0.0)
    args = ap.parse_args(argv)
    rows = sorted(audit(args.docx), key=lambda r: -r.ratio)
    for r in rows:
        if r.ratio >= args.min_ratio:
            print(
                f"p{r.index:4d} {r.revised:5d}/{r.chars:5d} = {r.ratio:5.2f} [{r.elements} marks] {r.text[:60]!r}"
            )


if __name__ == "__main__":
    main()
