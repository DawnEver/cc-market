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
    _first: int = field(default=1, repr=False)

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
        self._first = highest + 1
        self._ids = itertools.count(highest + 1)

    def accept(self, root) -> None:
        """Accept, under `root`, every revision this `Revision` wrote (ids from
        `start_ids_after` on); revisions already in the document stay as they are. Deleted rows
        and runs go, insertions are unwrapped, and a paragraph whose mark is deleted joins the
        paragraph after it (whose mark survives)."""

        def ours(mark):
            v = mark.get(qn("w:id"))
            return v is not None and v.isdigit() and int(v) >= self._first

        ins, dels = qn("w:ins"), qn("w:del")
        for tr in list(root.iter(qn("w:tr"))):
            if any(ours(m) for m in tr.findall(f"{qn('w:trPr')}/{dels}")):
                tr.getparent().remove(tr)
        joined = []
        for mark in [m for m in root.iter(ins, dels) if ours(m)]:
            parent = mark.getparent()
            if parent is None:
                continue
            if parent.tag in (qn("w:rPr"), qn("w:trPr")):
                if mark.tag == dels and parent.tag == qn("w:rPr"):
                    joined.append(parent.getparent().getparent())  # w:pPr/w:rPr -> w:p
                parent.remove(mark)
            elif mark.tag == dels:
                parent.remove(mark)
            else:
                for child in list(mark):
                    mark.addprevious(child)
                parent.remove(mark)
        for p in joined:
            if p.getparent() is None:
                continue
            kids = [c for c in p if c.tag != qn("w:pPr")]
            nxt = p.getnext()
            if nxt is not None and nxt.tag == qn("w:p"):
                at = 1 if nxt.find(qn("w:pPr")) is not None else 0
                for k, c in enumerate(kids):
                    nxt.insert(at + k, c)
                p.getparent().remove(p)
            elif all(c.tag in (qn("w:bookmarkStart"), qn("w:bookmarkEnd")) for c in kids):
                p.getparent().remove(p)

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
    word. `field_part`: the code part (begin .. separate) or end of a complex field whose result is
    diffed as ordinary units, so a changed result is revised inside the kept field. Otherwise
    atomic (other runs, a nested or result-less complex field, a simple field, a hyperlink, an
    insertion): kept whole, or deleted whole when any of its words changed."""

    elms: list
    text: str | None
    plain: bool = False
    start: int = 0
    field_part: str | None = None


def _field_delta(run):
    kinds = [f.get(qn("w:fldCharType")) for f in run.iter(qn("w:fldChar"))]
    return kinds.count("begin") - kinds.count("end")


# A run holding only these splits at any character: w:lastRenderedPageBreak is a layout cache
# Word rebuilds, so a piece drops it.
_SPLITTABLE = (qn("w:rPr"), qn("w:t"), qn("w:lastRenderedPageBreak"))


def _fld_kinds(elms):
    return [f.get(qn("w:fldCharType")) for e in elms for f in e.iter(qn("w:fldChar"))]


def _field_units(field):
    """A complex field's units: its code and end as the field parts around its result's own units when
    it is one unnested field with a result; otherwise one atomic unit."""
    if _fld_kinds(field) != ["begin", "separate", "end"]:
        return [_Unit(field, "".join(plain_text(e) for e in field))]
    sep = next(k for k, e in enumerate(field) if "separate" in _fld_kinds([e]))
    if (
        sep == len(field) - 1
        or any(plain_text(e) for e in field[: sep + 1])
        or "end" not in _fld_kinds(field[-1:])
    ):
        return [_Unit(field, "".join(plain_text(e) for e in field))]
    result = []
    for e in field[sep + 1 : -1]:
        if e.tag == qn("w:r"):
            result.append(_Unit([e], plain_text(e), all(c.tag in _SPLITTABLE for c in e)))
        else:
            result.append(_Unit([e], None))
    return [
        _Unit(field[: sep + 1], None, field_part="code"),
        *result,
        _Unit(field[-1:], None, field_part="end"),
    ]


def _paragraph_units(p_elm):
    units, field, depth = [], None, 0
    for child in p_elm:
        if field is not None:
            field.append(child)
            depth += _field_delta(child) if child.tag == qn("w:r") else 0
            if depth <= 0:
                units += _field_units(field)
                field = None
            continue
        if child.tag == qn("w:r") and _field_delta(child) > 0:
            field, depth = [child], _field_delta(child)
        elif child.tag == qn("w:r"):
            plain = all(c.tag in _SPLITTABLE for c in child)
            units.append(_Unit([child], plain_text(child), plain))
        elif child.tag in (qn("w:hyperlink"), qn("w:ins"), qn("w:fldSimple")):
            units.append(_Unit([child], plain_text(child)))
        else:
            units.append(_Unit([child], None))
    if field is not None:
        units.append(_Unit(field, "".join(plain_text(e) for e in field)))
    return units


def _drop_emptied_fields(out, field_parts, rev):
    """Delete the code and end runs of every split field whose result is now all deletions, so
    accepting removes the field instead of leaving an empty one Word would refill."""
    start = None
    for k, elm in enumerate(out):
        if field_parts.get(id(elm)) == "code" and start is None:
            start = k
        elif field_parts.get(id(elm)) == "end" and start is not None:
            result = [e for e in out[start + 1 : k] if id(e) not in field_parts]
            if not any(e.tag in (qn("w:r"), qn("w:ins")) for e in result):
                out[start : k + 1] = [
                    rev.delete(e) if id(e) in field_parts else e for e in out[start : k + 1]
                ]
            start = None


def _shows_bold(unit):
    """Is the unit's visible text bold? Only runs holding text count: a field's begin /
    separate / end runs carry formatting nobody sees (Word often bolds them in captions)."""
    return any(
        has_bold(r) for e in unit.elms for r in e.iter(qn("w:r")) if r.find(qn("w:t")) is not None
    )


def _shows_highlight(unit):
    """Is the unit's visible text highlighted (a w:highlight other than none)?"""
    return any(
        h.get(qn("w:val")) != "none"
        for e in unit.elms
        for r in e.iter(qn("w:r"))
        if r.find(qn("w:t")) is not None
        for h in r.iter(qn("w:highlight"))
    )


def _link_target(unit, link_part):
    """The URL of a unit that is a hyperlink, else None."""
    elm = unit.elms[0]
    if elm.tag != qn("w:hyperlink") or elm.get(qn("r:id")) is None:
        return None
    rel = link_part.rels.get(elm.get(qn("r:id")))
    return rel.target_ref if rel is not None else None


def _token_key(token, look):
    """A token's text and the look the markdown controls: (bold, highlight, link URL)."""
    return (" " if token.isspace() else norm_ws(token), look)


def _span_look(look, owner, a, b):
    """The look of old characters a..b: bold or highlighted if any of its runs is, so a word split
    across runs (a highlighted last letter) is compared as it shows."""
    looks = [look[id(owner[k])] for k in range(a, b)]
    return (any(x[0] for x in looks), any(x[1] for x in looks), looks[0][2])


def _md_look(fmt):
    return (
        fmt in ("b", "hl+b"),
        isinstance(fmt, str) and fmt.startswith("hl"),
        fmt[1] if isinstance(fmt, tuple) and fmt[0] == "link" else None,
    )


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
    look = {id(u): (_shows_bold(u), _shows_highlight(u), _link_target(u, link_part)) for u in units}
    okeys = [_token_key(old[a:b], _span_look(look, owner, a, b)) for a, b in otoks]
    nkeys = [_token_key(new[a:b], _md_look(new_fmt[a])) for a, b in ntoks]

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
            inserts.append((pos, i2 == i1, ntoks[j1][0], ntoks[j2 - 1][1]))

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
                inserts.append((b, False, *ntoks[j]))
                changed = True
    inserts.sort()

    def base_rpr(pos):
        for k in [*range(pos - 1, -1, -1), *range(pos, len(old))]:
            if owner[k].plain:
                return owner[k].elms[0].find(qn("w:rPr"))
        return None

    out = []

    def flush(upto, into_field=False):
        """Emit the insertions before `upto`; at a field's end also those replacing words that
        end there (a revised result), not pure additions after the field."""
        while inserts and (
            inserts[0][0] < upto or (inserts[0][0] == upto and not (into_field and inserts[0][1]))
        ):
            pos, _, a, b = inserts.pop(0)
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
    field_parts, at = {}, 0
    for u in units:
        if u.text is None:
            if u.field_part == "end":
                flush(at, into_field=True)
            field_parts.update((id(e), u.field_part) for e in u.elms if u.field_part)
            out.extend(u.elms)
            continue
        at = u.start + len(u.text)
        flush(u.start)
        end = u.start + len(u.text)
        if not u.plain:
            gone = any(deleted[u.start : end])
            out.extend(rev.delete(e) if gone else e for e in u.elms)
            continue
        cuts = {u.start, end}
        cuts |= {k for k in range(u.start + 1, end) if deleted[k] != deleted[k - 1]}
        cuts |= {pos for pos, *_ in inserts if u.start < pos < end}
        cuts = sorted(cuts)
        for x, y in itertools.pairwise(cuts):
            piece = _run_piece(u.elms[0], old[x:y])
            out.append(rev.delete(piece) if deleted[x] else piece)
            if y < end:
                flush(y)
    flush(len(old))
    _drop_emptied_fields(out, field_parts, rev)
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
    """A template block the md no longer carries, deleted as revisions."""
    if kind == "p":
        delete_paragraph(elm, rev)
    else:
        for tr in elm.iter(qn("w:tr")):
            for p in tr.iter(qn("w:p")):
                rev.delete_runs(p)
            rev.mark_row(tr, "w:del")
