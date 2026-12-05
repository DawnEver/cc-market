"""Read the knowledge base: its vocabulary, TSV files, a project's profile and a genre's chain.

Also the scope grammar shared by every stage (scope tokens and dimension conditions) and the
term helpers checkers use to match and rewrite vocabulary terms. Layout: ``knowledge/README.md``.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from dataclasses import field as _field
from pathlib import Path

from academia.core import paths

OBJECTS = ["prose", "figure", "table", "data", "equation", "reference", "caption"]
#: Folders of a source that are not manuscript objects: ``policy`` is how a venue handles a submission.
AREAS = [*OBJECTS, "policy"]
#: Where in the manuscript an item applies (the ``scope`` column); ``body`` is every section other than these.
PARTS = ["title", "abstract", "keywords", "introduction", "body", "conclusion"]
#: Generic parts a genre maps its section headings to (``[roles]`` in ``genre.toml``).
ROLES = ["summary", "objectives", "plan", "bio", "impact"]
#: Every scope token. Besides the parts: ``caption`` and ``prose`` (text outside captions), ``table``, the figure
#: kinds, and ``review-comment`` (a referee report). ``!<token>`` excludes; tokens are comma-separated.
SCOPES = [
    "all",
    *PARTS,
    *ROLES,
    "caption",
    "prose",
    "table",
    "data-plot",
    "schematic",
    "multi-panel",
    "review-comment",
]
KINDS = ["common", "genre", "venue", "field", "preset", "project"]
VOCAB_CLASSES = [
    "forbidden",
    "caution",
    "canonical",
    "hyphenate",
    "spelling",
    "collocation",
    "phrase",
]
RULE_KINDS = ["must", "principle", "process"]
#: Who applies a criterion: the author reviewing a draft, a reviewer reading someone else's manuscript, or both.
APPLIES = ["self", "peer", "both"]
FOLDER = {"genre": "genres", "venue": "venues", "field": "fields", "preset": "presets"}
HEADERS = {
    "rules": "id content source kind scope check statement why good bad provenance",
    "dimensions": "id content options unset_default owner why",
    "values": "id value evidence",
    "vocabulary": "term class replace when why source scope",
    "criteria": "id content source scope angle applies question why provenance",
    "profile": "kind id value evidence",
}
#: A scope token that gates a vocabulary term, a reviewer rule or a criterion on a dimension value: ``<dimension>=<value>`` or
#: ``<dimension>!=<value>`` (e.g. ``introduction.contribution-list!=none``).
CONDITION = re.compile(r"([a-z][\w.-]*?)(!?=)([\w-]+)", re.ASCII)
#: References an item or a template makes to another id: ``related: <id>, <id>`` and ``rule <id>``.
REFERENCE = re.compile(
    r"(?i:related):\s*((?:[a-z][\w-]*\.[\w.-]*\w\s*,\s*)*[a-z][\w-]*\.[\w.-]*\w)|\brule ([a-z][\w-]*\.[\w.-]*\w)",
    re.ASCII,
)
#: Rule-id namespaces that are language correctness: common only, never relaxed.
CORRECTNESS = re.compile(r"^(grammar|mech)\.")
PROJECT_DIR = (".academia",)


def knowledge_root() -> Path:
    return paths.knowledge_dir()


def rel_path(path: Path, base: Path) -> str:
    try:
        return path.relative_to(base).as_posix()
    except ValueError:
        return path.as_posix()


def read_tsv(
    file: Path, expect: str | None = None, base: Path | None = None
) -> tuple[list[dict], list[str]]:
    """Rows of a TSV file keyed by its header; each row carries ``_at`` (file:line)."""
    base = base or knowledge_root()
    lines = re.split(r"\r?\n", Path(file).read_text(encoding="utf-8"))
    header = lines[0].split("\t")
    at = rel_path(Path(file), Path(base))
    errors: list[str] = []
    if expect and " ".join(header) != HEADERS[expect]:
        errors.append(f'{at}:1: header must be "{HEADERS[expect].replace(" ", "<TAB>")}"')
    rows = []
    for i, line in enumerate(lines[1:]):
        if not line.strip():
            continue
        cells = line.split("\t")
        row = {"_at": f"{at}:{i + 2}"}
        for j, h in enumerate(header):
            row[h] = (cells[j] if j < len(cells) else "").strip()
        rows.append(row)
    return rows, errors


def find_project(start: Path | str | None = None) -> Path | None:
    """Nearest dir at or above ``start`` holding .academia/profile.tsv, else None."""
    d = Path(start or Path.cwd()).resolve()
    for cand in (d, *d.parents):
        if cand.joinpath(*PROJECT_DIR, "profile.tsv").exists():
            return cand
    return None


_TERM_FLAGS = {"i": re.IGNORECASE, "m": re.MULTILINE, "s": re.DOTALL}


def compile_term(term: str) -> re.Pattern:
    """A vocabulary term: ``/re/flags`` or a literal phrase (case-insensitive, word-bounded)."""
    m = re.match(r"^/(.*)/([a-z]*)$", term, re.DOTALL)
    if m:
        flags = re.ASCII
        for f in m.group(2):
            flags |= _TERM_FLAGS.get(f, 0)
        return re.compile(m.group(1), flags)
    pre = r"(?<![\w-])" if re.match(r"^\w", term, re.ASCII) else ""
    post = r"(?![\w-])" if re.search(r"\w$", term, re.ASCII) else ""
    return re.compile(pre + re.escape(term) + post, re.IGNORECASE | re.ASCII)


_GROUP_REF = re.compile(r"\\g<(\d+)>")


def expand_term(match: re.Match, repl: str) -> str:
    r"""*repl* with each ``\g<n>`` replaced by group n of *match* (``""`` if unmatched).

    Only group references are special; every other character, backslashes
    included, is literal, so a replacement such as ``\g<1>\,r/min`` keeps its
    LaTeX thin space.
    """
    return _GROUP_REF.sub(
        lambda g: (
            (match.group(int(g.group(1))) or "")
            if int(g.group(1)) <= match.re.groups
            else g.group(0)
        ),
        repl,
    )


def sub_term(pattern: re.Pattern | str, repl: str, text: str, count: int = 1) -> str:
    """Replace the first *count* matches of *pattern* in *text* by ``expand_term``."""
    rx = re.compile(pattern) if isinstance(pattern, str) else pattern
    return rx.sub(lambda m: expand_term(m, repl), text, count=count)


@dataclass
class Profile:
    genre: list[str] = _field(default_factory=list)
    venue: list[str] = _field(default_factory=list)
    field: list[str] = _field(default_factory=list)
    preset: list[str] = _field(default_factory=list)
    values: list[dict] = _field(default_factory=list)
    errors: list[str] = _field(default_factory=list)

    def names(self, kind: str) -> list[str]:
        return getattr(self, kind)


def _subdirs(d: Path) -> list[str]:
    return sorted(p.name for p in d.iterdir() if p.is_dir()) if d.exists() else []


def read_profile(
    root: Path | None, k: Path | None = None, extra: dict[str, list[str]] | None = None
) -> Profile:
    """A project's profile.tsv plus sources named on the command line (``extra``)."""
    k = k or knowledge_root()
    p = Profile()
    rows: list[dict] = []
    if root:
        rows, errors = read_tsv(
            Path(root).joinpath(*PROJECT_DIR, "profile.tsv"), "profile", Path(root)
        )
        p.errors.extend(errors)
    for kind, names in (extra or {}).items():
        rows += [
            {"kind": kind, "id": n, "value": "", "evidence": "", "_at": f"--{kind} {n}"}
            for n in names
        ]
    for r in rows:
        kind = r["kind"]
        if kind == "genre" and p.genre and r["id"] not in p.genre:
            p.errors.append(
                f'{r["_at"]}: genre "{r["id"]}" given but genre "{p.genre[0]}" is already selected; '
                "a project has one genre (a genre may extend another in genre.toml)"
            )
        elif kind in FOLDER:
            if not (k / FOLDER[kind] / r["id"]).exists():
                have = ", ".join(_subdirs(k / FOLDER[kind])) or "none"
                wf = {
                    "genre": "genre-authoring",
                    "field": "field-reading",
                    "preset": "style-profiling",
                }.get(kind, "ruling-capture")
                p.errors.append(
                    f'{r["_at"]}: no {kind} source "{r["id"]}" in knowledge/{FOLDER[kind]}/ (have: {have}); '
                    f"create it with the {wf} workflow"
                )
            elif r["id"] not in p.names(kind):
                p.names(kind).append(r["id"])
        elif kind == "dimension":
            p.values.append(
                {"id": r["id"], "value": r["value"], "evidence": r["evidence"], "_at": r["_at"]}
            )
        else:
            p.errors.append(
                f'{r["_at"]}: unknown profile kind "{kind}" (genre, venue, field, preset or dimension)'
            )
    return p


def walk_files(d: Path) -> list[Path]:
    if not d.exists():
        return []
    out: list[Path] = []
    for f in sorted(d.iterdir(), key=lambda x: x.name):
        out += walk_files(f) if f.is_dir() else [f]
    return out


def genre_chain(k: Path, genre: str) -> tuple[list[tuple[str, dict]], list[str]]:
    """``[(parent, spec), (genre, spec)]`` from ``genre.toml``: one ``extends`` level, known roles only."""
    errors: list[str] = []

    def load(name: str) -> dict:
        f = k / "genres" / name / "genre.toml"
        at = f"knowledge/genres/{name}/genre.toml"
        if not f.exists():
            return {"_at": at}
        try:
            spec = tomllib.loads(f.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as e:
            errors.append(f"{at}: not valid TOML: {e}")
            return {"_at": at}
        roles = spec.get("roles", {})
        for role, heads in roles.items():
            if role not in ROLES:
                errors.append(
                    f'{at}: role "{role}" is not a role ({", ".join(ROLES)}); map the heading to one of them'
                )
            if not (isinstance(heads, list) and all(isinstance(h, str) for h in heads)):
                errors.append(
                    f'{at}: role "{role}" must list section headings, e.g. ["Objectives"]'
                )
        spec["roles"] = {r: h for r, h in roles.items() if r in ROLES and isinstance(h, list)}
        spec["_at"] = at
        return spec

    spec = load(genre)
    parent = spec.get("extends")
    if not parent:
        return [(genre, spec)], errors
    if not (k / "genres" / parent).is_dir():
        have = ", ".join(_subdirs(k / "genres")) or "none"
        errors.append(
            f'{spec["_at"]}: parent genre "{parent}" not in knowledge/genres/ (have: {have})'
        )
        return [(genre, spec)], errors
    pspec = load(parent)
    if pspec.get("extends"):
        errors.append(
            f'{pspec["_at"]}: genre {parent} extends "{pspec["extends"]}" but is the parent of {genre}; '
            "extends is one level only: fold the grandparent into it or extend it directly"
        )
    return [(parent, pspec), (genre, spec)], errors


def scope_tokens(item: dict) -> list[str]:
    return [t.strip() for t in item.get("scope", "").split(",")]


def conditions_of(item: dict) -> list[tuple[str, str, str]]:
    """The dimension conditions of an item's scope: ``(dimension, "=" or "!=", value)``."""
    return [m.groups() for t in scope_tokens(item) if (m := CONDITION.fullmatch(t))]


def scope_errors(scope: str) -> list[str]:
    """Tokens of a ``scope`` cell that are neither in SCOPES nor a dimension condition."""
    return [
        t
        for t in (x.strip().lstrip("!") for x in scope.split(","))
        if t not in SCOPES and not CONDITION.fullmatch(t)
    ]


def in_scope(item: dict, scope: str | None) -> bool:
    """An item applies to ``scope`` when it names it or ``all`` and does not exclude it."""
    if not scope:
        return True
    tokens = [t for t in scope_tokens(item) if not CONDITION.fullmatch(t)]
    return f"!{scope}" not in tokens and (
        scope in tokens or "all" in tokens or all(t.startswith("!") for t in tokens)
    )
