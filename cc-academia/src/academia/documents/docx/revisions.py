"""Tracked changes: who and when (`Revision`), and how a changed paragraph becomes revisions --
word by word (`diff_paragraph`: unchanged words keep their runs, removed words become w:del in their
own formatting, added words w:ins formatted like the neighbouring run) or whole blocks deleted."""

import copy
import datetime
import difflib
import itertools
import re
from dataclasses import dataclass, field

from docx.oxml import OxmlElement
from lxml import etree

from academia.documents.docx.anchors import headers_footers
from academia.documents.docx.runs import (
    MATH,
    equation,
    has_bold,
    make_element,
    make_run,
    md_plain,
    norm_ws,
    plain_text,
)
from academia.documents.markdown import inline_spans
from academia.documents.ooxml import qn


@dataclass
class Revision:
    """Who and when every tracked change of one render is attributed to, and how finely a
    changed paragraph is diffed: `granularity` "word" (only the changed words) or "block"
    (the whole old paragraph deleted, the whole new one inserted). `block_sections` names
    sections (heading text, or the text of the paragraph that starts one, case-insensitive)
    diffed at "block" granularity whatever `granularity` says, e.g. a renumbered reference list.

    Ids are drawn from one counter per render; `render` starts it above every
    `w:id` already in the document, so revision ids never collide.
    """

    author: str
    when: datetime.datetime
    granularity: str = "word"
    block_sections: tuple[str, ...] = ()
    _ids: itertools.count = field(default_factory=lambda: itertools.count(1), repr=False)

    @classmethod
    def now(
        cls, author: str, granularity: str = "word", block_sections: tuple[str, ...] = ()
    ) -> "Revision":
        when = datetime.datetime.now(datetime.UTC).replace(microsecond=0)
        return cls(author, when, granularity, tuple(block_sections))

    def starts_block_section(self, text: str) -> bool:
        """Whether a heading or paragraph with markdown `text` starts a block section."""
        title = norm_ws(md_plain(text)).rstrip(":").casefold()
        return any(title == name.strip().casefold() for name in self.block_sections)

    @property
    def date(self) -> str:
        return self.when.astimezone(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    def start_ids_after(self, highest: int) -> None:
        self._ids = itertools.count(highest + 1)

    def mark(self, parent, tag):
        """A new `w:ins` / `w:del` element carrying this revision's id, author and date."""
        return parent.makeelement(
            qn(tag),
            {
                qn("w:id"): str(next(self._ids)),
                qn("w:author"): self.author,
                qn("w:date"): self.date,
            },
        )

    def mark_paragraph(self, p_elm, tag):
        """Mark a paragraph's mark inserted or deleted (w:pPr/w:rPr/w:ins|w:del)."""
        ppr = p_elm.find(qn("w:pPr"))
        if ppr is None:
            ppr = p_elm.makeelement(qn("w:pPr"), {})
            p_elm.insert(0, ppr)
        rpr = ppr.find(qn("w:rPr"))
        if rpr is None:
            rpr = ppr.makeelement(qn("w:rPr"), {})
            ppr.append(rpr)
        rpr.append(self.mark(rpr, tag))

    def mark_row(self, tr, tag):
        """Mark a table row inserted or deleted (w:trPr/w:ins|w:del)."""
        trpr = tr.find(qn("w:trPr"))
        if trpr is None:
            trpr = tr.makeelement(qn("w:trPr"), {})
            tbl_pr_ex = tr.find(qn("w:tblPrEx"))
            if tbl_pr_ex is not None:
                tbl_pr_ex.addnext(trpr)
            else:
                tr.insert(0, trpr)
        trpr.append(self.mark(trpr, tag))

    def delete_runs(self, parent):
        """Turn the runs directly under `parent` (a paragraph, hyperlink or insertion) into
        deletions: each run is wrapped in w:del and its w:t / w:instrText become w:delText /
        w:delInstrText. Existing deletions are left as they are."""
        for child in list(parent):
            self.delete(child)

    def delete(self, elm):
        """Delete one run (wrapped in w:del, its w:t / w:instrText turned into w:delText /
        w:delInstrText) or every run inside a hyperlink, insertion or smart tag; other elements
        are left alone. Returns the element now standing in `elm`'s place."""
        if elm.tag == qn("w:r"):
            for t in elm.findall(qn("w:t")):
                t.tag = qn("w:delText")
            for t in elm.findall(qn("w:instrText")):
                t.tag = qn("w:delInstrText")
            d = self.mark(elm, "w:del")
            if elm.getparent() is not None:
                elm.addprevious(d)
            d.append(elm)
            return d
        if elm.tag in (qn("w:hyperlink"), qn("w:ins"), qn("w:smartTag")):
            self.delete_runs(elm)
        return elm


def highest_id(doc):
    """The highest numeric w:id in the body, headers and footers."""
    roots = [doc.element.body] + [c._element for _, c in headers_footers(doc)]
    ids = [
        int(v)
        for root in roots
        for e in root.iter()
        if (v := e.get(qn("w:id"))) is not None and v.isdigit()
    ]
    return max(ids, default=0)


def enable_track_revisions(doc):
    """Ensure Word opens the output with revision tracking enabled."""
    settings = doc.settings.element
    if settings.find(qn("w:trackRevisions")) is None:
        settings.append(OxmlElement("w:trackRevisions"))


def replace_block(p_elm, text, link_part, rev):
    """The whole old paragraph as one w:del, the whole new text as one w:ins after it. Runs
    inside hyperlinks or earlier insertions are deleted in place (a w:del holds only runs)."""
    deletion = rev.mark(p_elm, "w:del")
    last = None
    for child in list(p_elm):
        if child.tag == qn("w:r"):
            for t in child.findall(qn("w:t")):
                t.tag = qn("w:delText")
            for t in child.findall(qn("w:instrText")):
                t.tag = qn("w:delInstrText")
            if deletion.getparent() is None:
                child.addprevious(deletion)
            deletion.append(child)
            last = deletion
        elif child.tag in (qn("w:hyperlink"), qn("w:ins"), qn("w:smartTag")):
            rev.delete_runs(child)
            last = child
        elif child.tag == qn("w:del"):
            last = child
    insertion = rev.mark(p_elm, "w:ins")
    if last is not None:
        last.addnext(insertion)
    else:
        p_elm.append(insertion)
    base = next((r.find(qn("w:rPr")) for r in deletion.findall(qn("w:r"))), None)
    for text_i, fmt in inline_spans(text):
        insertion.append(make_run(p_elm, text_i, fmt, link_part, base))


# ---------------------------------------------------- word-level revisions

# Words, digit runs, whitespace runs and single punctuation marks. Digits split from letters so a
# superscript citation number glued to a word ("shown12") stays its own token.
_WORD_TOKEN = re.compile(r"[^\W\d]+|\d+|\s+|[^\w\s]")


@dataclass
class _Unit:
    """Paragraph children diffed as one piece. `text` None: passed through untouched (w:pPr,
    bookmarks, earlier deletions, ...). `plain`: one run of w:rPr + w:t that may be split per
    word. Otherwise atomic (other runs, a whole complex field, a hyperlink, an insertion): kept
    whole, or deleted whole when any of its words changed."""

    elms: list
    text: str | None
    plain: bool = False
    start: int = 0


def _field_delta(run):
    kinds = [f.get(qn("w:fldCharType")) for f in run.iter(qn("w:fldChar"))]
    return kinds.count("begin") - kinds.count("end")


# A run holding only these splits at any character: w:lastRenderedPageBreak is a layout cache
# Word rebuilds, so a piece drops it.
_SPLITTABLE = (qn("w:rPr"), qn("w:t"), qn("w:lastRenderedPageBreak"))


def _paragraph_units(p_elm):
    units, field, depth = [], None, 0
    for child in p_elm:
        if field is not None:
            field.append(child)
            depth += _field_delta(child) if child.tag == qn("w:r") else 0
            if depth <= 0:
                units.append(_Unit(field, "".join(plain_text(e) for e in field)))
                field = None
            continue
        if child.tag == qn("w:r") and _field_delta(child) > 0:
            field, depth = [child], _field_delta(child)
        elif child.tag == qn("w:r"):
            plain = all(c.tag in _SPLITTABLE for c in child)
            units.append(_Unit([child], plain_text(child), plain))
        elif child.tag in (qn("w:hyperlink"), qn("w:ins")):
            units.append(_Unit([child], plain_text(child)))
        else:
            units.append(_Unit([child], None))
    if field is not None:
        units.append(_Unit(field, "".join(plain_text(e) for e in field)))
    return units


def _token_key(token, bold):
    return (" " if token.isspace() else norm_ws(token), bold)


def _squeeze(text, spans):
    """The text of token `spans` with all whitespace removed."""
    return "".join(re.sub(r"\s+", "", text[a:b]) for a, b in spans)


def _join_hunks(opcodes, okeys):
    """Opcodes with every equal span of whitespace alone between two changes folded into one
    change, so adjacent changed words become one deletion and one insertion."""
    joined = []
    for k, op in enumerate(opcodes):
        tag, i1, i2, _, j2 = op
        between = 0 < k < len(opcodes) - 1 and all(okeys[i][0].isspace() for i in range(i1, i2))
        if joined and joined[-1][0] != "equal" and (tag != "equal" or between):
            joined[-1] = ("replace", joined[-1][1], i2, joined[-1][3], j2)
        else:
            joined.append(op)
    return joined


def _merge_revisions(p_elm):
    """Fold each w:ins / w:del into an identical-kind sibling right before it, and join its runs
    that share formatting, so a change of k words is O(k) elements."""
    previous = None
    for elm in list(p_elm):
        if (
            previous is not None
            and elm.tag == previous.tag
            and elm.tag in (qn("w:ins"), qn("w:del"))
        ):
            for run in list(elm):
                previous.append(run)
            p_elm.remove(elm)
            continue
        previous = elm
    for mark in p_elm.findall(qn("w:ins")) + p_elm.findall(qn("w:del")):
        last = None
        for run in list(mark):
            if (
                last is not None
                and run.tag == last.tag == qn("w:r")
                and _run_text_only(run)
                and _run_text_only(last)
                and _rpr_xml(run) == _rpr_xml(last)
            ):
                lt, rt = _texts(last)[-1], _texts(run)
                lt.text = (lt.text or "") + "".join(t.text or "" for t in rt)
                lt.set(qn("xml:space"), "preserve")
                mark.remove(run)
                continue
            last = run


def _texts(run):
    return run.findall(qn("w:t")) or run.findall(qn("w:delText"))


def _run_text_only(run):
    return all(c.tag in (qn("w:rPr"), qn("w:t"), qn("w:delText")) for c in run) and _texts(run)


def _rpr_xml(run):
    rpr = run.find(qn("w:rPr"))
    return b"" if rpr is None else etree.tostring(rpr)


def diff_paragraph(p_elm, text, link_part, rev):
    """Rewrite a paragraph as word-level revisions against markdown `text`: unchanged words keep
    their runs, removed words are w:del in their own formatting, added words are w:ins formatted
    like the neighbouring run (the markdown deciding bold, italic, highlight and code)."""
    units = _paragraph_units(p_elm)
    old, owner = "", []
    for u in units:
        if u.text is not None:
            u.start = len(old)
            old += u.text
            owner += [u] * len(u.text)
    pieces = inline_spans(text)
    new = "".join(t for t, _ in pieces)
    new_fmt = [f for t, f in pieces for _ in t]

    otoks = [m.span() for m in _WORD_TOKEN.finditer(old)]
    ntoks = [m.span() for m in _WORD_TOKEN.finditer(new)]
    bold = {id(u): any(has_bold(e) for e in u.elms) for u in units}
    okeys = [_token_key(old[a:b], bold[id(owner[a])]) for a, b in otoks]
    nkeys = [_token_key(new[a:b], new_fmt[a] in ("b", "hl+b")) for a, b in ntoks]

    deleted = [False] * len(old)
    inserts, kept = [], []
    matcher = difflib.SequenceMatcher(None, okeys, nkeys, autojunk=False)
    for tag, i1, i2, j1, j2 in _join_hunks(matcher.get_opcodes(), okeys):
        if tag == "equal":
            kept += zip(range(i1, i2), range(j1, j2), strict=True)
            continue
        olds = [i for i in range(i1, i2) if not okeys[i][0].isspace()]
        news = [j for j in range(j1, j2) if not nkeys[j][0].isspace()]
        if _squeeze(old, otoks[i1:i2]) == _squeeze(new, ntoks[j1:j2]) and {
            okeys[i][1] for i in olds
        } == {nkeys[j][1] for j in news}:
            # Only whitespace differs: the original runs stay, no revision.
            if len(olds) == len(news):
                kept += zip(olds, news, strict=True)
            continue
        for a, b in otoks[i1:i2]:
            deleted[a:b] = [True] * (b - a)
        if j2 > j1:
            pos = otoks[i2 - 1][1] if i2 > i1 else (otoks[i1][0] if i1 < len(otoks) else len(old))
            inserts.append((pos, ntoks[j1][0], ntoks[j2 - 1][1]))

    # An atomic unit with any changed word is deleted whole; its unchanged words are re-inserted.
    changed = True
    while changed:
        changed = False
        broken = {id(owner[k]) for k in range(len(old)) if deleted[k] and not owner[k].plain}
        for i, j in list(kept):
            a, b = otoks[i]
            if any(id(owner[k]) in broken for k in range(a, b)):
                kept.remove((i, j))
                deleted[a:b] = [True] * (b - a)
                inserts.append((b, *ntoks[j]))
                changed = True
    inserts.sort()

    def base_rpr(pos):
        for k in [*range(pos - 1, -1, -1), *range(pos, len(old))]:
            if owner[k].plain:
                return owner[k].elms[0].find(qn("w:rPr"))
        return None

    out = []

    def flush(upto):
        while inserts and inserts[0][0] <= upto:
            pos, a, b = inserts.pop(0)
            ins = rev.mark(p_elm, "w:ins")
            for fmt, group in itertools.groupby(range(a, b), key=lambda k: new_fmt[k]):
                chars = list(group)
                run_text = new[chars[0] : chars[-1] + 1]
                if fmt in MATH:  # an equation stands beside the insertion, not inside it
                    if len(ins):
                        out.append(ins)
                        ins = rev.mark(p_elm, "w:ins")
                    out.append(equation(run_text, fmt))
                    continue
                ins.append(make_run(p_elm, run_text, fmt, link_part, base_rpr(pos)))
            if len(ins):
                out.append(ins)

    for child in list(p_elm):
        p_elm.remove(child)
    for u in units:
        if u.text is None:
            out.extend(u.elms)
            continue
        flush(u.start)
        end = u.start + len(u.text)
        if not u.plain:
            gone = any(deleted[u.start : end])
            out.extend(rev.delete(e) if gone else e for e in u.elms)
            continue
        cuts = {u.start, end}
        cuts |= {k for k in range(u.start + 1, end) if deleted[k] != deleted[k - 1]}
        cuts |= {pos for pos, _, _ in inserts if u.start < pos < end}
        cuts = sorted(cuts)
        for x, y in itertools.pairwise(cuts):
            piece = _run_piece(u.elms[0], old[x:y])
            out.append(rev.delete(piece) if deleted[x] else piece)
            if y < end:
                flush(y)
    flush(len(old))
    p_elm.extend(out)
    _merge_revisions(p_elm)


def _run_piece(run, text):
    """A copy of a plain run holding `text`."""
    piece = copy.deepcopy(run)
    for t in [*piece.findall(qn("w:t")), *piece.findall(qn("w:lastRenderedPageBreak"))]:
        piece.remove(t)
    t = make_element(piece, "w:t")
    t.text = text
    if text != text.strip():
        t.set(qn("xml:space"), "preserve")
    piece.append(t)
    return piece


def delete_paragraph(p_elm, rev):
    """Delete a paragraph: its runs and its paragraph mark, so accepting removes it."""
    rev.delete_runs(p_elm)
    rev.mark_paragraph(p_elm, "w:del")


def delete_block(kind, elm, rev):
    """A template block the md no longer carries: removed, or deleted as revisions."""
    if rev is None:
        elm.getparent().remove(elm)
    elif kind == "p":
        delete_paragraph(elm, rev)
    else:
        for tr in elm.iter(qn("w:tr")):
            for p in tr.iter(qn("w:p")):
                rev.delete_runs(p)
            rev.mark_row(tr, "w:del")
