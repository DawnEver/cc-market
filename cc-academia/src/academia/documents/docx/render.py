"""markdown → docx patch-back renderer.

Reads a `academia-docx extract` transcript (.md), walks the ORIGINAL template .docx
(which still carries the `ccxN` bookmarks), and patches each anchored block
with the md's content. Original layout and styles survive; unanchored
(new) blocks are inserted after the previous anchored block.

Usage:  academia-docx render <input.md> <template.docx> [output.docx] [--author NAME]
            [--revision-granularity word|block] [--block-section TITLE]... [--no-track-changes]

Review mode is the default: every change is a tracked change stamped with the
`Revision` author and time, so the user can accept or reject it in Word's
Review pane. At `word` granularity (default) a changed paragraph is diffed
word by word: unchanged words keep their runs, removed words become w:del in
their original formatting, added words become w:ins formatted like their
neighbouring run. At `block` granularity the whole old paragraph is a w:del
beside the whole new one as w:ins. Inserted paragraphs and table rows, and deleted ones,
are revisions too. Blocks whose md content equals the template's current
text are left untouched (no revision). A `revision` of None writes a clean
copy — only when the user explicitly asks for one.
"""

import copy
import datetime
import difflib
import itertools
import os
import re
from dataclasses import dataclass, field

from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.table import Table
from docx.text.paragraph import Paragraph
from lxml import etree

from academia.documents.docx.escape import unescape
from academia.documents.ooxml import qn

ANCHOR_PREFIX = "ccx"
ANCHOR_ONLY = re.compile(r"^<!--\s*(ccx\d+)\s*-->$")
HEADING_LINE = re.compile(r"^(#{1,6})\s*(?:<!--\s*(ccx\d+)\s*-->)?\s*(.*)$")
LIST_LINE = re.compile(r"^\s*(?:[-*]|\d+\.)\s+(?:<!--\s*(ccx\d+)\s*-->)?\s*(.*)$")
HEADER_LINE = re.compile(r"^>\s*\*\*(HEADER|FOOTER)\*\*\s*(?:<!--\s*(ccx\d+)\s*-->)?\s*(.*)$")
# A line made only of `![alt](path)` images → one centred picture paragraph;
# several images on one line share the text width side by side.
IMAGE_TOKEN = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)\)")
IMAGE_LINE = re.compile(r"^\s*(?:!\[[^\]]*\]\([^)\s]+\)\s*)+$")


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
        title = _norm_ws(_md_plain(text)).rstrip(":").casefold()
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


def _highest_id(doc):
    """The highest numeric w:id in the body, headers and footers."""
    roots = [doc.element.body] + [c._element for s in doc.sections for c in (s.header, s.footer)]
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


# ------------------------------------------------------------ inline markdown

# A backslash escape (`\*`, `\|`, ...) is one literal character inside any token; `unescape`
# (shared with extract's `escape`) decodes every token's text.
_ESC = r"\\."
TOKEN_RE = re.compile(
    rf"(\*\*(?:{_ESC}|[^*\\])+\*\*|\*(?:{_ESC}|[^*\\])+\*|`(?:{_ESC}|[^`\\])+`"
    rf"|\[(?:{_ESC}|[^\]\\])*\]\([^)]*\)|(?:{_ESC}|[^*`\\])+|.)"
)
# `==text==` yellow highlight — split BEFORE the plain tokeniser, whose
# greedy catch-all would otherwise swallow it mid-text.
HL_RE = re.compile(r"==(.*?)==")


def parse_inline(text):
    """→ [(text, fmt)] with fmt in '', 'b', 'i', 'code', 'hl', 'hl+b',
    'hl+i', 'hl+code', or ('link', url). `==text==` renders as yellow
    highlight in Word; `==**text**==` combines highlight + bold."""
    tokens = []
    pos = 0
    for m in HL_RE.finditer(text):
        if m.start() > pos:
            _parse_inline_plain(text[pos : m.start()], tokens)
        inner = m.group(1)
        sub = parse_inline(inner)
        if len(sub) == 1 and sub[0][1] in ("b", "i", "code"):
            tokens.append((sub[0][0], "hl+" + sub[0][1]))
        else:
            tokens.append((inner, "hl"))
        pos = m.end()
    if pos < len(text):
        _parse_inline_plain(text[pos:], tokens)
    return tokens


def _parse_inline_plain(text, tokens):
    for m in TOKEN_RE.finditer(text):
        tok = m.group(0)
        if tok.startswith("**") and tok.endswith("**") and len(tok) > 4:
            tokens.append((unescape(tok[2:-2]), "b"))
        elif tok.startswith("*") and tok.endswith("*") and len(tok) > 2:
            tokens.append((unescape(tok[1:-1]), "i"))
        elif tok.startswith("`") and tok.endswith("`") and len(tok) > 2:
            tokens.append((unescape(tok[1:-1]), "code"))
        else:
            link = re.fullmatch(r"\[(.*)\]\(([^)]*)\)", tok)
            if link:
                tokens.append((unescape(link.group(1)), ("link", link.group(2))))
            else:
                tokens.append((unescape(tok), ""))


def _make_element(elm, tag, attrs=None):
    e = elm.makeelement(qn(tag), attrs or {})
    return e


def _new_run(paragraph, text, fmt, link_part, rev):
    """Append one run. A `rev` wraps the run in a w:ins revision."""
    elm = paragraph._p
    holder = elm
    if rev is not None:
        holder = rev.mark(elm, "w:ins")
        elm.append(holder)
    holder.append(_make_run(elm, text, fmt, link_part))


_MD_FORMAT_TAGS = ("w:b", "w:bCs", "w:i", "w:iCs", "w:highlight")


def _make_run(elm, text, fmt, link_part, base_rpr=None):
    """One run (inside a w:hyperlink for a link) carrying inline-markdown `fmt`. A `base_rpr`
    (the neighbouring run's formatting) is copied first; the markdown then decides bold,
    italic, highlight and code. w:t keeps leading/trailing spaces with xml:space="preserve" —
    without it Word silently drops run-boundary spaces (e.g. 'adding ==GBP 200,000== by' →
    'addingGBP…by')."""
    run = _make_element(elm, "w:r")
    outer = run
    if isinstance(fmt, tuple) and fmt[0] == "link":
        rel = link_part.relate_to(fmt[1], RT.HYPERLINK, is_external=True)
        outer = _make_element(elm, "w:hyperlink", {qn("r:id"): rel.rId})
        outer.append(run)
        fmt = ""
    rpr = copy.deepcopy(base_rpr) if base_rpr is not None else _make_element(elm, "w:rPr")
    for tag in _MD_FORMAT_TAGS:
        for e in rpr.findall(qn(tag)):
            rpr.remove(e)
    hl = fmt in ("hl", "hl+b", "hl+i", "hl+code")
    sub = fmt[3:] if hl else fmt
    if hl:
        rpr.append(_make_element(elm, "w:highlight", {qn("w:val"): "yellow"}))
    if sub == "b":
        rpr.append(_make_element(elm, "w:b"))
    elif sub == "i":
        rpr.append(_make_element(elm, "w:i"))
    elif sub == "code":
        for e in rpr.findall(qn("w:rFonts")):
            rpr.remove(e)
        rpr.append(
            _make_element(elm, "w:rFonts", {qn("w:ascii"): "Consolas", qn("w:hAnsi"): "Consolas"})
        )
    if len(rpr):
        run.append(rpr)
    t = _make_element(elm, "w:t")
    t.text = text
    if text != text.strip():
        t.set(qn("xml:space"), "preserve")
    run.append(t)
    return outer


def _plain_text(elm):
    """Concatenated text of all w:t under elm (template current content)."""
    return "".join(t.text or "" for t in elm.iter(qn("w:t")))


def _md_plain(text):
    """Strip inline markdown markers from an md block's text so it can be
    compared with the template's plain text. Without this, every block whose
    md carries `**bold**`/`==highlight==`/link markers looks "changed" and
    gets rewritten (and revision-marked) even though the text is identical."""
    return "".join(t for t, _ in parse_inline(text))


def _norm_ws(s):
    """Collapse whitespace runs so unchanged template text isn't misjudged as
    changed: the docx carries double spaces and NBSP that the md copy writes as
    single spaces. Every other character (curly vs straight quotes, dashes) is
    compared exactly — changing one is a real edit."""
    return re.sub(r"\s+", " ", s).strip()


def _has_bold(elm):
    return any(
        r.find(qn("w:rPr")) is not None and r.find(qn("w:rPr")).find(qn("w:b")) is not None
        for r in elm.iter(qn("w:r"))
    )


def _unchanged(template_elm, md_text):
    """Same plain text (whitespace/quote-normalised) AND no formatting the
    md adds that the template text doesn't carry. The second clause keeps
    answer marks like "Select one: Yes / **No**" — same text, but the bold
    is an intentional change — while template headings (already bold in the
    docx) and untouched instruction lines stay pristine."""
    if _norm_ws(_plain_text(template_elm)) != _norm_ws(_md_plain(md_text)):
        return False
    adds_bold = any(f in ("b", "hl+b") for _, f in parse_inline(md_text))
    return not (adds_bold and not _has_bold(template_elm))


def set_paragraph_md(p, text, link_part, rev=None, granularity=None):
    """Replace a paragraph's runs with parsed inline markdown.
    Keeps w:pPr and any ccx bookmark pair (the round-trip anchors).
    With a `rev`, blocks whose content is unchanged are left untouched (no
    revision); a changed block is diffed word by word (`granularity`, default
    `rev.granularity`, "word") or is one w:del of all its old runs beside one w:ins
    of the new ones ("block").
    Without one, the old runs are simply replaced."""
    elm = p._p
    if rev is not None and _unchanged(elm, text):
        return  # unchanged — template text stays pristine, no revision
    if rev is not None and not _norm_ws(_md_plain(text)):
        delete_paragraph(elm, rev)
        return
    if rev is not None and (granularity or rev.granularity) == "word":
        _diff_paragraph(elm, text, link_part, rev)
        return
    if rev is not None:
        _replace_block(elm, text, link_part, rev)
        return
    for child in list(elm):
        if child.tag not in (qn("w:pPr"), qn("w:bookmarkStart"), qn("w:bookmarkEnd")):
            elm.remove(child)
    for text_i, fmt in parse_inline(text):
        _new_run(p, text_i, fmt, link_part, None)


def _replace_block(p_elm, text, link_part, rev):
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
    for text_i, fmt in parse_inline(text):
        insertion.append(_make_run(p_elm, text_i, fmt, link_part, base))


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
                units.append(_Unit(field, "".join(_plain_text(e) for e in field)))
                field = None
            continue
        if child.tag == qn("w:r") and _field_delta(child) > 0:
            field, depth = [child], _field_delta(child)
        elif child.tag == qn("w:r"):
            plain = all(c.tag in _SPLITTABLE for c in child)
            units.append(_Unit([child], _plain_text(child), plain))
        elif child.tag in (qn("w:hyperlink"), qn("w:ins")):
            units.append(_Unit([child], _plain_text(child)))
        else:
            units.append(_Unit([child], None))
    if field is not None:
        units.append(_Unit(field, "".join(_plain_text(e) for e in field)))
    return units


def _token_key(token, bold):
    return (" " if token.isspace() else _norm_ws(token), bold)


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


def _diff_paragraph(p_elm, text, link_part, rev):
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
    pieces = parse_inline(text)
    new = "".join(t for t, _ in pieces)
    new_fmt = [f for t, f in pieces for _ in t]

    otoks = [m.span() for m in _WORD_TOKEN.finditer(old)]
    ntoks = [m.span() for m in _WORD_TOKEN.finditer(new)]
    bold = {id(u): any(_has_bold(e) for e in u.elms) for u in units}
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
                ins.append(_make_run(p_elm, run_text, fmt, link_part, base_rpr(pos)))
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
    t = _make_element(piece, "w:t")
    t.text = text
    if text != text.strip():
        t.set(qn("xml:space"), "preserve")
    piece.append(t)
    return piece


def delete_paragraph(p_elm, rev):
    """Delete a paragraph: its runs and its paragraph mark, so accepting removes it."""
    rev.delete_runs(p_elm)
    rev.mark_paragraph(p_elm, "w:del")


def _delete_block(kind, elm, rev):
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


def _cell_plain(cell):
    """All paragraphs of a cell joined — a template cell can hold one
    sentence split across several paragraphs (e.g. the T&D description),
    so comparing only paras[0] would misjudge it as changed."""
    return " ".join(_plain_text(p._p) for p in cell.paragraphs)


def set_cell_text(cell, text, link_part, rev=None):
    """One md cell -> the cell's first paragraph. Further paragraphs are removed;
    with a `rev` they are deleted as revisions (runs and paragraph marks), so
    accepting merges the cell into one paragraph and rejecting restores it."""
    paras = cell.paragraphs
    if rev is not None and _norm_ws(_cell_plain(cell)) == _norm_ws(_md_plain(text)):
        return  # unchanged cell — leave as-is (multi-paragraph layout kept)
    if rev is None:
        for extra in paras[1:]:
            extra._p.getparent().remove(extra._p)
    else:
        for extra in paras[1:]:
            rev.delete_runs(extra._p)
        for merged in paras[:-1]:
            rev.mark_paragraph(merged._p, "w:del")
    set_paragraph_md(paras[0], text, link_part, rev=rev)


# -------------------------------------------------------------- md parsing


# One table cell up to its closing unescaped `|` (escapes stay for parse_inline to decode).
_CELL = re.compile(r"((?:\\.|[^|\\])*)\|")


def _parse_table(lines):
    rows = []
    for line in lines:
        cells = [c.strip() for c in _CELL.findall(line.strip().removeprefix("|"))]
        # separator row = every cell is dashes; empty cells are DATA, not separators
        if cells and all(c and re.fullmatch(r":?-{3,}:?", c) for c in cells):
            continue
        rows.append(cells)
    return rows


PARA_ANCHOR = re.compile(r"^<!--\s*(ccx\d+)\s*-->\s*(.*)$")
PLAIN_COMMENT = re.compile(r"^<!--.*-->$")


def _parse_md_full(text):
    """→ list of block dicts:
    {kind: 'empty'|'para'|'heading'|'list'|'header'|'table',
     anchor: id|None, text?, level?, rows?}
    Tables are consumed contiguously (index-based loop)."""
    lines = text.splitlines()
    blocks = []
    pending = None
    i = 0
    while i < len(lines):
        raw = lines[i]
        line = raw.rstrip()
        m = ANCHOR_ONLY.match(line)
        if m:
            pending = m.group(1)
            i += 1
            continue
        if not line.strip():
            if pending:
                blocks.append({"kind": "empty", "anchor": pending})
                pending = None
            i += 1
            continue
        if line.lstrip().startswith("|"):
            tbl = [line]
            i += 1
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                tbl.append(lines[i].rstrip())
                i += 1
            blocks.append({"kind": "table", "anchor": pending, "rows": _parse_table(tbl)})
            pending = None
            continue
        m = HEADER_LINE.match(line)
        if m:
            blocks.append({"kind": "header", "anchor": m.group(2), "text": m.group(3)})
            i += 1
            continue
        m = HEADING_LINE.match(line)
        if m:
            blocks.append(
                {
                    "kind": "heading",
                    "anchor": m.group(2),
                    "level": len(m.group(1)),
                    "text": m.group(3),
                }
            )
            i += 1
            continue
        m = LIST_LINE.match(line)
        if m:
            blocks.append({"kind": "list", "anchor": m.group(1), "text": m.group(2)})
            i += 1
            continue
        if not pending and IMAGE_LINE.match(line):
            blocks.append(
                {
                    "kind": "image",
                    "anchor": None,
                    "paths": [m.group(2) for m in IMAGE_TOKEN.finditer(line)],
                }
            )
            i += 1
            continue
        m = PARA_ANCHOR.match(line)  # extraction format: <!-- ccxN --> text
        if m:
            blocks.append({"kind": "para", "anchor": m.group(1), "text": m.group(2)})
            i += 1
            continue
        if PLAIN_COMMENT.match(line):
            i += 1  # metadata comment (e.g. transcript header) — skip
            continue
        blocks.append({"kind": "para", "anchor": pending, "text": line})
        pending = None
        i += 1
    if pending:
        blocks.append({"kind": "empty", "anchor": pending})
    return blocks


# ---------------------------------------------------------------- anchors


def _block_anchors(root, anchors):
    """Find ccxN bookmarkStart elements under `root`; record target block."""
    for bm in root.iter(qn("w:bookmarkStart")):
        name = bm.get(qn("w:name") or "")
        if not name.startswith(ANCHOR_PREFIX):
            continue
        parent = bm.getparent()
        if parent.tag == qn("w:p"):
            anchors[name] = ("p", parent)
        else:
            nxt = bm.getnext()
            if nxt is not None and nxt.tag in (qn("w:p"), qn("w:tbl")):
                anchors[name] = (nxt.tag.rsplit("}", 1)[-1], nxt)


def build_anchor_map(doc):
    anchors = {}
    _block_anchors(doc.element.body, anchors)
    for section in doc.sections:
        for container in (section.header, section.footer):
            _block_anchors(container._element, anchors)
    return anchors


# ------------------------------------------------------------- table sync


def sync_table(table, md_rows, link_part, rev=None):
    """Fill table from md rows. Grid-indexed: row.cells maps 1:1 to md cells
    (merged cells are written at every spanned position — same tc, same text).
    Extra rows copy the last row's layout with its content cleared; with a
    `rev` they are inserted rows, and rows the md dropped are deleted rows
    (kept in the table until the deletion is accepted)."""
    nrows = len(md_rows)
    rows = [row._tr for row in table.rows]
    for tr in rows[nrows:]:
        if rev is None:
            tr.getparent().remove(tr)
            continue
        for p in tr.iter(qn("w:p")):
            rev.delete_runs(p)
        rev.mark_row(tr, "w:del")
    while len(rows) < nrows:
        new = copy.deepcopy(rows[-1])
        for p in new.iter(qn("w:p")):
            for child in list(p):
                if child.tag != qn("w:pPr"):
                    p.remove(child)
        for trpr in new.findall(qn("w:trPr")):
            for mark in [*trpr.findall(qn("w:ins")), *trpr.findall(qn("w:del"))]:
                trpr.remove(mark)
        rows[-1].addnext(new)
        rows.append(new)
        if rev is not None:
            rev.mark_row(new, "w:ins")
    for r in range(nrows):
        cells = table.rows[r].cells
        for c in range(min(len(cells), len(md_rows[r]))):
            set_cell_text(cells[c], md_rows[r][c], link_part, rev=rev)


# --------------------------------------------------------------- insert


def insert_block(doc, body_elm, cursor, block, link_part, rev=None):
    """Insert an unanchored block after cursor; returns the new element.
    With a `rev`, the whole new block is an insertion: its runs, its paragraph
    marks and, for a table, every row."""
    if block["kind"] == "table":
        t = doc.add_table(
            rows=len(block["rows"]), cols=max((len(r) for r in block["rows"]), default=1)
        )
        if "Table Grid" in [s.name for s in doc.styles]:
            t.style = doc.styles["Table Grid"]
        tbl = t._tbl
        body_elm.remove(tbl)
        cursor.addnext(tbl)
        _fill_new_table(t, block["rows"], link_part, rev)
        return tbl
    if block["kind"] == "image":
        return _insert_images(doc, body_elm, cursor, block["paths"], rev)
    # paragraph-like
    style = f"Heading {block.get('level', 1)}" if block["kind"] == "heading" else None
    p = doc.add_paragraph("", style=style) if style else doc.add_paragraph()
    body_elm.remove(p._p)
    cursor.addnext(p._p)
    if style is None:
        _inherit_paragraph_properties(p._p, cursor)
    if rev is not None:
        rev.mark_paragraph(p._p, "w:ins")
    for text_i, fmt in parse_inline(block.get("text", "")):
        _new_run(p, text_i, fmt, link_part, rev)
    return p._p


def _inherit_paragraph_properties(p_elm, previous):
    """A new paragraph continues the block before it: style, numbering, indentation and
    spacing are copied from its w:pPr (without that paragraph's revision marks or section
    break), so a reference added after a numbered reference stays numbered."""
    if previous.tag != qn("w:p") or previous.find(qn("w:pPr")) is None:
        return
    ppr = copy.deepcopy(previous.find(qn("w:pPr")))
    for tag in ("w:rPr", "w:sectPr", "w:pPrChange"):
        for e in ppr.findall(qn(tag)):
            ppr.remove(e)
    old = p_elm.find(qn("w:pPr"))
    if old is not None:
        p_elm.remove(old)
    p_elm.insert(0, ppr)


def _fill_new_table(table, md_rows, link_part, rev):
    """A new table has nothing to delete: write each cell as an insertion and
    mark every row and paragraph mark inserted."""
    for r, row in enumerate(table.rows):
        if rev is not None:
            rev.mark_row(row._tr, "w:ins")
        for c, cell in enumerate(row.cells):
            p = cell.paragraphs[0]
            if rev is not None:
                rev.mark_paragraph(p._p, "w:ins")
            text = md_rows[r][c] if c < len(md_rows[r]) else ""
            for text_i, fmt in parse_inline(text):
                _new_run(p, text_i, fmt, link_part, rev)


def _insert_images(doc, body_elm, cursor, paths, rev):
    """Centred paragraph holding the pictures, scaled to share text width."""
    sec = doc.sections[-1]
    width = int((sec.page_width - sec.left_margin - sec.right_margin) * 0.95 / len(paths))
    p = doc.add_paragraph()
    p.alignment = 1  # centre
    body_elm.remove(p._p)
    cursor.addnext(p._p)
    for n, path in enumerate(paths, 1):
        if not os.path.isfile(path):
            raise FileNotFoundError(f"image not found: {path}")
        run = p.add_run()
        run.add_picture(path, width=width)
        if n < len(paths):
            run.add_text(" ")
        if rev is not None:
            ins = rev.mark(p._p, "w:ins")
            run._r.addprevious(ins)
            ins.append(run._r)
    if rev is not None:
        rev.mark_paragraph(p._p, "w:ins")
    return p._p


# ----------------------------------------------------------------- main


def render(md_path, docx_path, out_path, revision):
    """Patch `md_path` into a copy of `docx_path` at `out_path`. `revision` (a
    `Revision`) writes every change as a tracked change; None writes a clean copy."""
    template_path = os.path.normcase(os.path.abspath(docx_path))
    output_path = os.path.normcase(os.path.abspath(out_path))
    same_file = template_path == output_path
    if not same_file and os.path.exists(out_path):
        same_file = os.path.samefile(docx_path, out_path)
    if same_file:
        raise ValueError("output path must not overwrite the template docx")

    with open(md_path, encoding="utf-8") as f:
        md_text = f.read()
    doc = Document(docx_path)
    rev = revision
    if rev is not None:
        enable_track_revisions(doc)
        rev.start_ids_after(_highest_id(doc))
    body_elm = doc.element.body
    anchors = build_anchor_map(doc)
    link_part = doc.part

    blocks = _parse_md_full(md_text)
    md_dir = os.path.dirname(os.path.abspath(md_path))
    for block in blocks:  # image paths are relative to the md file
        if block["kind"] == "image":
            block["paths"] = [os.path.join(md_dir, p) for p in block["paths"]]
    anchor_errors = []
    for block in blocks:
        anchor = block["anchor"]
        if not anchor:
            continue
        entry = anchors.get(anchor)
        if entry is None:
            anchor_errors.append(f"{anchor}: not found in template")
            continue
        actual_kind = entry[0]
        expected_kind = "tbl" if block["kind"] == "table" else "p"
        if actual_kind != expected_kind:
            anchor_errors.append(
                f"{anchor}: markdown expects {expected_kind}, template contains {actual_kind}"
            )
    if anchor_errors:
        raise ValueError("invalid markdown anchors: " + "; ".join(anchor_errors))

    kept = {block["anchor"] for block in blocks if block["anchor"]}
    for name, (kind, elm) in anchors.items():
        if name not in kept:
            _delete_block(kind, elm, rev)

    cursor = None
    granularity = None  # None: the revision's own; "block" inside a block section
    for block in blocks:
        if rev is not None and block["kind"] in ("heading", "para"):
            if rev.starts_block_section(block.get("text", "")):
                granularity = "block"
            elif block["kind"] == "heading":
                granularity = None
        if block["anchor"]:
            entry = anchors.get(block["anchor"])
            kind, elm = entry
            if kind == "p" and block["kind"] != "table":
                p = Paragraph(elm, doc)
                set_paragraph_md(p, block.get("text", ""), link_part, rev, granularity)
            elif kind == "tbl" and block["kind"] == "table":
                sync_table(Table(elm, doc), block["rows"], link_part, rev=rev)
            if elm.getparent() is body_elm:  # only body blocks position inserts
                cursor = elm
        else:
            if cursor is None:
                cursor = body_elm[0]
            cursor = insert_block(doc, body_elm, cursor, block, link_part, rev=rev)

    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    doc.save(out_path)
    return out_path
