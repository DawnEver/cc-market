"""Prose-checker state: the configuration compiled once into word lists, patterns and the dimension and
severity lookups every check family reads (check/prose.py runs the families)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from academia.knowledge.load import compile_term
from academia.knowledge.resolve import Config, conditions_hold, dim

KIND_SEVERITY = {"must": "error", "principle": "warn", "process": "info"}


def _rule_of(v: dict, rules: dict) -> str:
    return v["why"].split(":")[0].strip()


def part_of(section: str) -> str:
    """The manuscript part (resolve.PARTS, or ``caption``) a section title belongs to."""
    low = section.lower()
    for p in ("caption", "title", "abstract", "keywords", "introduction", "conclusion"):
        if low.startswith(p):
            return p
    return "body"


def strip_why(why: str) -> str:
    return re.sub(r"^[\w.-]+:\s*", "", why, count=1, flags=re.A)


@dataclass
class State:
    cfg: Config
    used: set[str] = field(default_factory=set)
    flagged: list[dict] = field(default_factory=list)
    connectives: list[str] = field(default_factory=list)
    #: Established noun compounds ("power density"): an adjective before one stays unhyphenated.
    noun_compounds: set[str] = field(default_factory=set)
    opener_re: list[re.Pattern] = field(default_factory=list)
    self_verbs: list[str] = field(default_factory=list)
    pairs: dict[str, dict] = field(default_factory=dict)
    morph: dict[str, list[dict]] = field(default_factory=dict)
    keep: set[str] = field(default_factory=set)
    keep_end: list[str] = field(default_factory=list)
    slash_units: set[str] = field(default_factory=set)
    unit_symbols: set[str] = field(default_factory=set)

    def D(self, dim_id: str) -> str:
        return dim(self.cfg, dim_id, self.used)

    def sev(self, rule_id: str) -> str:
        return KIND_SEVERITY.get(self.cfg.rules.get(rule_id, {}).get("kind", ""), "warn")


def prepare(cfg: Config) -> State:
    """Build the checker state once per configuration."""
    st = State(cfg)
    vocab = [
        v
        for v in cfg.vocabulary
        if v["content"] in ("prose", "data", "reference", "caption") and conditions_hold(cfg, v)
    ]
    st.flagged = [
        {**v, "re": compile_term(v["term"]), "rule": _rule_of(v, cfg.rules)}
        for v in vocab
        if v["class"] not in ("phrase", "spelling") and v["when"] not in ("opener-run", "self-verb")
    ]
    st.connectives = [v["term"] for v in vocab if v["class"] == "phrase" and v["when"] == "opener"]
    contrast = st.D("connective.contrast")
    if contrast != "none":
        st.connectives += [c.strip().capitalize() for c in contrast.split(",")]
    st.noun_compounds = {v["term"].lower() for v in vocab if v["when"] == "noun-compound"}
    st.opener_re = [compile_term(v["term"]) for v in vocab if v["when"] == "opener-run"]
    st.self_verbs = [
        re.sub(r"^/|/[a-z]*$", "", v["term"]) for v in vocab if v["when"] == "self-verb"
    ]
    sp = [v for v in vocab if v["class"] == "spelling"]
    st.pairs = {"british": {}, "american": {}}
    for v in sp:
        if v["when"] == "pair":
            st.pairs["british"][v["term"].lower()] = (v["replace"], v["why"])
            st.pairs["american"][v["replace"].lower()] = (v["term"], v["why"])
    st.morph = {
        "british": [v for v in sp if v["when"] == "to-british"],
        "american": [v for v in sp if v["when"] == "to-american"],
    }
    st.keep = {v["term"] for v in sp if v["when"] == "keep"}
    st.keep_end = [v["term"] for v in sp if v["when"] == "keep-ending"]
    st.slash_units = {u["unit"] for u in cfg.data["units"] if "/" in u["unit"]}
    st.unit_symbols = {u["unit"] for u in cfg.data["units"]}
    return st
