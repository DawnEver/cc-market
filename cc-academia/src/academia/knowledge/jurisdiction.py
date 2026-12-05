"""Load each knowledge source and enforce jurisdiction: an item written in a source that does not
own it is an error naming where it belongs. Then merge the dimension values and check every
cross-reference. Rules: ``knowledge/README.md`` (Jurisdiction).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from dataclasses import field as _field
from pathlib import Path

from academia.knowledge.load import (
    APPLIES,
    AREAS,
    CORRECTNESS,
    FOLDER,
    KINDS,
    PROJECT_DIR,
    REFERENCE,
    RULE_KINDS,
    SCOPES,
    VOCAB_CLASSES,
    Profile,
    compile_term,
    conditions_of,
    read_tsv,
    rel_path,
    scope_errors,
    scope_tokens,
    walk_files,
)


def _check_option(d: dict, value: str) -> bool:
    o = d["options"]
    if o == "words":
        return value == "none" or bool(re.fullmatch(r"[A-Za-z][\w' -]*(,[A-Za-z][\w' -]*)*", value))
    if o == "range":
        return bool(re.fullmatch(r"\d+-\d+", value))
    for part in o.split(","):
        m = re.fullmatch(r"(int|num):([\d.]+)-([\d.]+)", part)
        if m:
            try:
                v = float(value)
            except ValueError:
                continue
            if (
                value != ""
                and float(m.group(2)) <= v <= float(m.group(3))
                and (m.group(1) == "num" or v.is_integer())
            ):
                return True
        elif part == value:
            return True
    return False


def _label(origin: dict) -> str:
    return (
        origin["kind"] if origin["kind"] == origin["name"] else f"{origin['kind']} {origin['name']}"
    )


@dataclass
class Loaded:
    """What the sources hold, gathered before the cross-checks."""

    k: Path
    errors: list[str]
    rules: dict[str, dict] = _field(default_factory=dict)
    criteria: dict[str, dict] = _field(default_factory=dict)
    defs: dict[str, dict] = _field(default_factory=dict)
    vocabulary: list[dict] = _field(default_factory=list)
    templates: list[dict] = _field(default_factory=list)
    values: list[dict] = _field(default_factory=list)
    data: dict[str, list[dict]] = _field(default_factory=lambda: {"units": [], "palettes": []})
    gated: list[tuple[dict, str]] = _field(default_factory=list)

    @staticmethod
    def where(s: dict, content: str, file: str) -> str:
        src = "common" if s["kind"] == "common" else f"{FOLDER[s['kind']]}/{s['name']}"
        return f"knowledge/{src}/{content}/{file}"

    def scope_ok(self, item: dict, what: str, conditions: bool = False) -> None:
        if conditions:
            self.gated.append((item, what))
        elif conditions_of(item):
            self.errors.append(
                f"{item['_at']}: {what} scope has a dimension condition; only a vocabulary term, a reviewer rule or a criterion can be gated"
            )
        bad = scope_errors(item.get("scope", ""))
        if bad:
            self.errors.append(
                f'{item["_at"]}: {what} scope "{", ".join(bad)}" is not a scope ({", ".join(SCOPES)}); name the manuscript part it applies to'
            )

    def term_ok(self, v: dict) -> None:
        self.scope_ok(v, f'term "{v["term"]}"', True)
        try:
            compile_term(v["term"])
        except re.error as e:
            self.errors.append(f"{v['_at']}: bad term {v['term']}: {e}")

    def add_rules(self, file: Path, s: dict, content: str, origin: dict) -> None:
        k = self.k
        rows, errs = read_tsv(file, "rules", k)
        self.errors.extend(errs)
        for r in rows:
            at, rid = r["_at"], r["id"]
            if r["source"] != s["kind"]:
                self.errors.append(
                    f'{at}: rule {rid} says source "{r["source"]}" but sits in a {s["kind"]} source; move it to the {r["source"]} source or fix the column'
                )
            if r["content"] != content:
                self.errors.append(
                    f'{at}: rule {rid} has content "{r["content"]}"; it belongs in {self.where(s, r["content"], "rules.tsv")}'
                )
            if r["kind"] not in RULE_KINDS:
                self.errors.append(
                    f'{at}: rule {rid} kind "{r["kind"]}" must be {", ".join(RULE_KINDS)}'
                )
            if not re.fullmatch(r"lint:[\w-]+|reviewer|human", r["check"], re.ASCII):
                self.errors.append(
                    f'{at}: rule {rid} check "{r["check"]}" must be lint:<check>, reviewer or human'
                )
            if CORRECTNESS.match(rid) and s["kind"] != "common":
                self.errors.append(
                    f"{at}: {rid} is a correctness rule; it belongs in knowledge/common/{content}/rules.tsv and no source can relax it"
                )
            if s["kind"] == "venue" and r["kind"] != "must":
                self.errors.append(
                    f'{at}: venue rule {rid} is "{r["kind"]}"; a venue holds format requirements (must) only, so a principle belongs in common or the field'
                )
            prev = self.rules.get(rid)
            if prev:
                if prev["origin"]["kind"] == "common":
                    tail = " (common); sources never override or relax another source: add a dimension or a new rule id instead"
                elif prev["origin"]["kind"] == "genre" == s["kind"]:
                    tail = f" (parent genre {prev['origin']['name']}); a child genre adds rules and never redefines its parent's"
                else:
                    tail = "; each fact lives in one place"
                self.errors.append(f"{at}: rule {rid} is already defined at {prev['_at']}{tail}")
                continue
            self.scope_ok(r, f"rule {rid}", not r["check"].startswith("lint:"))
            self.rules[rid] = {**r, "origin": origin}

    def add_criteria(self, file: Path, s: dict, content: str, origin: dict) -> None:
        k = self.k
        rows, errs = read_tsv(file, "criteria", k)
        self.errors.extend(errs)
        for c in rows:
            at, cid = c["_at"], c["id"]
            if c["source"] != s["kind"]:
                self.errors.append(
                    f'{at}: criterion {cid} says source "{c["source"]}" but sits in a {s["kind"]} source'
                )
            if c["content"] != content:
                self.errors.append(
                    f'{at}: criterion {cid} has content "{c["content"]}"; it belongs in {self.where(s, c["content"], "criteria.tsv")}'
                )
            if c["applies"] not in APPLIES:
                self.errors.append(
                    f'{at}: criterion {cid} applies "{c["applies"]}" must be {", ".join(APPLIES)}'
                )
            if cid in self.criteria or cid in self.rules:
                prev = self.criteria.get(cid) or self.rules[cid]
                self.errors.append(
                    f"{at}: criterion {cid} is already defined at {prev['_at']}; each fact lives in one place"
                )
                continue
            self.scope_ok(c, f"criterion {cid}", True)
            self.criteria[cid] = {**c, "origin": origin}

    def add_dimensions(self, file: Path, s: dict, content: str) -> None:
        k = self.k
        if s["kind"] != "common":
            self.errors.append(
                f"{rel_path(file, k)}: dimension definitions live in knowledge/common/{content}/dimensions.tsv; a {s['kind']} source sets values in {content}/values.tsv"
            )
            return
        rows, errs = read_tsv(file, "dimensions", k)
        self.errors.extend(errs)
        for d in rows:
            if d["content"] != content:
                self.errors.append(
                    f'{d["_at"]}: dimension {d["id"]} has content "{d["content"]}"; it belongs in knowledge/common/{d["content"]}/dimensions.tsv'
                )
            if any(o not in KINDS for o in d["owner"].split(",")):
                self.errors.append(
                    f'{d["_at"]}: dimension {d["id"]} owner "{d["owner"]}" must be one of {", ".join(KINDS)}'
                )
            if d["id"] in self.defs:
                self.errors.append(
                    f"{d['_at']}: dimension {d['id']} already defined at {self.defs[d['id']]['_at']}"
                )
            else:
                self.defs[d["id"]] = d

    def add_vocabulary(self, file: Path, s: dict, content: str, origin: dict) -> None:
        k = self.k
        rows, errs = read_tsv(file, "vocabulary", k)
        self.errors.extend(errs)
        for v in rows:
            if v["source"] != s["kind"]:
                self.errors.append(
                    f'{v["_at"]}: term "{v["term"]}" says source "{v["source"]}" but sits in a {s["kind"]} source'
                )
            if v["class"] not in VOCAB_CLASSES:
                self.errors.append(
                    f'{v["_at"]}: class "{v["class"]}" must be one of {", ".join(VOCAB_CLASSES)}'
                )
            if v["class"] == "spelling" and s["kind"] != "common":
                self.errors.append(
                    f"{v['_at']}: spelling pairs are language correctness; they belong in knowledge/common/prose/vocabulary/spelling.tsv"
                )
            if s["kind"] == "preset" and v["class"] != "phrase":
                self.errors.append(
                    f'{v["_at"]}: term "{v["term"]}" is {v["class"]}; a preset holds dimension values and recommended phrases only, '
                    "so a flagged term belongs in common, a field or the project vocabulary"
                )
                continue
            self.term_ok(v)
            self.vocabulary.append({**v, "content": content, "origin": origin})

    def add_source(self, s: dict) -> None:
        """Every file of one knowledge source, each checked against its form."""
        k, plugin = self.k, self.k.parent
        for file in walk_files(s["dir"]):
            rel = rel_path(file, s["dir"])
            content, *rest = rel.split("/")
            name = "/".join(rest)
            if not rest:
                continue  # README.md, SOURCES.md, lens.toml
            if content not in AREAS:
                self.errors.append(
                    f'{rel}: "{content}" is not an object type or area ({", ".join(AREAS)})'
                )
                continue
            origin = {"kind": s["kind"], "name": s["name"]}
            if s["kind"] == "preset" and not (
                name == "values.tsv" or (name.startswith("vocabulary/") and name.endswith(".tsv"))
            ):
                self.errors.append(
                    f"{rel_path(file, k)}: a preset holds dimension values and recommended phrases only; "
                    "a rule, criterion or template belongs in common, a venue or a field"
                )
                continue
            if name.startswith("templates/") and name.endswith(".md"):
                self.templates.append(
                    {"path": rel_path(file, plugin), "content": content, **origin}
                )
            elif content == "policy" and name.endswith(".toml"):
                continue  # referee parameters, read by academia.referee.policy
            elif name == "rules.tsv":
                self.add_rules(file, s, content, origin)
            elif name == "criteria.tsv":
                self.add_criteria(file, s, content, origin)
            elif name == "dimensions.tsv":
                self.add_dimensions(file, s, content)
            elif name == "values.tsv":
                rows, errs = read_tsv(file, "values", k)
                self.errors.extend(errs)
                self.values += [{**v, "content": content, "origin": origin} for v in rows]
            elif name.startswith("vocabulary/") and name.endswith(".tsv"):
                self.add_vocabulary(file, s, content, origin)
            elif s["kind"] == "common" and content == "data" and name == "units.tsv":
                self.data["units"] = read_tsv(file, None, k)[0]
            elif s["kind"] == "common" and content == "figure" and name == "palettes.tsv":
                self.data["palettes"] = read_tsv(file, None, k)[0]
            elif not name.endswith(".md"):
                self.errors.append(
                    f"{rel_path(file, k)}: unknown knowledge file; see knowledge/README.md for the six forms"
                )

    def add_project(self, root: Path, profile: Profile) -> None:
        """The project's vocabulary.tsv, rules.tsv and profile dimension values."""
        pdir = root.joinpath(*PROJECT_DIR)
        origin = {"kind": "project", "name": "project"}
        if (pdir / "vocabulary.tsv").exists():
            rows, errs = read_tsv(pdir / "vocabulary.tsv", "vocabulary", root)
            self.errors.extend(errs)
            for v in rows:
                if v["source"] != "project":
                    self.errors.append(
                        f'{v["_at"]}: term "{v["term"]}" says source "{v["source"]}"; a project file holds project terms only'
                    )
                if v["class"] == "spelling":
                    self.errors.append(
                        f"{v['_at']}: spelling pairs belong in knowledge/common/prose/vocabulary/spelling.tsv"
                    )
                self.term_ok(v)
                self.vocabulary.append({**v, "content": "prose", "origin": origin})
        if (pdir / "rules.tsv").exists():
            rows, errs = read_tsv(pdir / "rules.tsv", "rules", root)
            self.errors.extend(errs)
            for r in rows:
                if CORRECTNESS.match(r["id"]):
                    self.errors.append(
                        f"{r['_at']}: {r['id']} is a correctness rule; it belongs in knowledge/common"
                    )
                if r["id"] in self.rules:
                    self.errors.append(
                        f"{r['_at']}: rule {r['id']} is already defined at {self.rules[r['id']]['_at']}; a project never overrides another source"
                    )
                    continue
                self.rules[r["id"]] = {**r, "origin": origin}

    def add_profile_values(self, profile: Profile) -> None:
        """Dimension values the project profile sets."""
        for v in profile.values:
            self.values.append(
                {
                    **v,
                    "content": self.defs.get(v["id"], {}).get("content"),
                    "origin": {"kind": "project", "name": "project"},
                }
            )

    def merge_dimensions(self) -> dict[str, dict]:
        """Each defined dimension with its value: owner, option and same-kind conflict checks."""
        dimensions: dict[str, dict] = {
            i: {
                "id": i,
                "content": d["content"],
                "owner": d["owner"],
                "options": d["options"],
                "why": d["why"],
                "value": d["unset_default"],
                "source": None,
                "evidence": "",
                "default_used": True,
            }
            for i, d in self.defs.items()
        }
        for v in self.values:
            d = self.defs.get(v["id"])
            ok = v["origin"]["kind"]
            if not d:
                self.errors.append(
                    f'{v["_at"]}: no dimension "{v["id"]}" is defined; define it in knowledge/common/<content>/dimensions.tsv first'
                )
                continue
            if ok not in d["owner"].split(","):
                place = " or ".join(
                    '<paper>/.academia/profile.tsv, kind "dimension"'
                    if o == "project"
                    else f"knowledge/{FOLDER.get(o, 'common')}/<name>/{d['content']}/values.tsv"
                    for o in d["owner"].split(",")
                )
                self.errors.append(
                    f"{v['_at']}: dimension {v['id']} is owned by {d['owner']}, not {ok}; set it in the {d['owner']} source ({place})"
                )
                continue
            if d["content"] != v["content"]:
                self.errors.append(
                    f"{v['_at']}: dimension {v['id']} is a {d['content']} dimension; its value belongs in {d['content']}/values.tsv"
                )
            if not _check_option(d, v["value"]):
                self.errors.append(
                    f'{v["_at"]}: {v["id"]}="{v["value"]}" is not one of the options "{d["options"]}"'
                )
                continue
            if not v["evidence"]:
                self.errors.append(
                    f"{v['_at']}: {v['id']} has no evidence (a quoted corpus sentence or a dated user ruling)"
                )
            cur = dimensions[v["id"]]
            if cur["source"] and cur["value"] != v["value"]:
                self.errors.append(
                    f'{v["_at"]}: {v["id"]}="{v["value"]}" conflicts with "{cur["value"]}" from {cur["source"]} ({cur["_at"]}); '
                    f"two {ok} sources disagree — the project must name only one of them or the sources must agree"
                )
                continue
            cur.update(
                value=v["value"],
                source=_label(v["origin"]),
                evidence=v["evidence"],
                default_used=False,
                _at=v["_at"],
            )
        return dimensions

    def check_references(self) -> None:
        """Every id a vocabulary entry, a gated scope, a criterion or a template names is live."""
        plugin = self.k.parent
        # Vocabulary "why" names its rule; the rule must exist in the effective set. A flagged entry
        # (every class but phrase) must name one, so each lint hit carries a rule id.
        for v in self.vocabulary:
            rid = v["why"].split(":")[0].strip()
            if v["class"] != "phrase" and rid not in self.rules:
                self.errors.append(
                    f'{v["_at"]}: term "{v["term"]}" is flagged but its why does not start with a rule id in the effective rules ("<rule id>: <remedy>")'
                )
            elif (
                re.fullmatch(r"[a-z][\w-]*\.[\w.-]+", rid, re.ASCII)
                and rid not in self.rules
                and rid not in self.defs
            ):
                self.errors.append(
                    f'{v["_at"]}: term "{v["term"]}" names rule {rid}, which is not in the effective rules (add the source that defines it to the profile)'
                )

        # Dimension conditions in a scope name a defined dimension and one of its options.
        for item, what in self.gated:
            for dim_id, _, value in conditions_of(item):
                d = self.defs.get(dim_id)
                cond = next(t for t in scope_tokens(item) if t.startswith(dim_id))
                if not d:
                    self.errors.append(
                        f'{item["_at"]}: {what} condition "{cond}": no dimension {dim_id}'
                    )
                elif not _check_option(d, value):
                    self.errors.append(
                        f'{item["_at"]}: {what} condition "{cond}": {value} is not an option of {dim_id} ({d["options"]})'
                    )

        # Every "related: <id>" and "rule <id>" in a criterion or template names a live item.
        live = {*self.rules, *self.criteria, *self.defs}
        texts = [
            (c["_at"], f"criterion {c['id']}", f"{c['question']} {c['why']}")
            for c in self.criteria.values()
        ] + [
            (t["path"], "template", (plugin / t["path"]).read_text(encoding="utf-8"))
            for t in self.templates
        ]
        for at, what, text in texts:
            for listed, single in REFERENCE.findall(text):
                for ref in [x.strip() for x in (listed or single).split(",")]:
                    if ref not in live:
                        self.errors.append(
                            f"{at}: {what} names {ref}, which is not a rule, criterion or dimension in the effective set; "
                            "point it at the live id (MAPPING.tsv records retired ones)"
                        )
