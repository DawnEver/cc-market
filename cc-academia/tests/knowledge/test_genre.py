"""Genre axis: genre sources, one-level extends, roles as scope tokens, jurisdiction."""

from __future__ import annotations

from academia.knowledge.explain import context_index
from academia.knowledge.load import SCOPES
from academia.knowledge.resolve import resolve
from knowledge_tree import RULE_HEAD, cleanup, knowledge_tree, profile, rule, run_cli, tmp_tree, tsv

PROPOSAL = {
    "genres/proposal/genre.toml": '[roles]\nobjectives = ["Objectives"]\nbio = ["Biography"]\n',
    "genres/proposal/prose/rules.tsv": tsv([RULE_HEAD, rule("proposal.aims", "prose", "genre")]),
}
TUTORIAL = {
    "genres/tutorial/genre.toml": 'extends = "proposal"\n[roles]\nobjectives = ["Tutorial Goal"]\n',
    "genres/tutorial/prose/rules.tsv": tsv(
        [
            RULE_HEAD,
            [
                *rule("tutorial.goal", "prose", "genre")[:4],
                "objectives",
                "reviewer",
                "State the goal.",
                "w",
                "",
                "",
                "p",
            ],
        ]
    ),
}


def configured(extra, genre=None):
    k = knowledge_tree(extra)
    rows = [["genre", genre]] if genre else []
    p = tmp_tree({".academia/profile.tsv": profile(rows)})
    try:
        return resolve(p, knowledge=k)
    finally:
        cleanup(k)
        cleanup(p)


def test_role_tokens_are_scopes():
    for r in ("summary", "objectives", "plan", "bio", "impact"):
        assert r in SCOPES


def test_no_genre_row_loads_no_genre():
    cfg = configured({**PROPOSAL})
    assert cfg.errors == []
    assert "proposal.aims" not in cfg.rules
    assert cfg.roles == {}


def test_genre_loads_its_source_and_roles():
    cfg = configured({**PROPOSAL}, "proposal")
    assert cfg.errors == []
    assert cfg.rules["proposal.aims"]["origin"] == {"kind": "genre", "name": "proposal"}
    assert cfg.roles == {"objectives": ["Objectives"], "bio": ["Biography"]}


def test_extends_loads_parent_first_and_child_roles_win():
    cfg = configured({**PROPOSAL, **TUTORIAL}, "tutorial")
    assert cfg.errors == []
    assert {"proposal.aims", "tutorial.goal"} <= set(cfg.rules)
    names = [s["name"] for s in cfg.sources if s["kind"] == "genre"]
    assert names == ["proposal", "tutorial"]
    assert cfg.roles == {"objectives": ["Tutorial Goal"], "bio": ["Biography"]}


def test_role_scope_is_running_text_and_takes_all_items_too():
    cfg = configured({**PROPOSAL, **TUTORIAL}, "tutorial")
    lines = "\n".join(context_index(cfg, "write", "objectives"))
    assert "tutorial.goal" in lines
    assert "proposal.aims" in lines  # scope all: a role is running text, common principles apply
    assert "tutorial.goal" not in "\n".join(context_index(cfg, "write", "body"))


def test_unknown_genre_is_an_error():
    assert 'no genre source "nope"' in "\n".join(configured({**PROPOSAL}, "nope").errors)


def test_two_genre_rows_is_an_error():
    k = knowledge_tree({**PROPOSAL, **TUTORIAL})
    p = tmp_tree({".academia/profile.tsv": profile([["genre", "proposal"], ["genre", "tutorial"]])})
    try:
        assert "one genre" in "\n".join(resolve(p, knowledge=k).errors)
    finally:
        cleanup(k)
        cleanup(p)


def test_genre_row_source_must_be_genre():
    bad = {
        **PROPOSAL,
        "genres/proposal/prose/rules.tsv": tsv([RULE_HEAD, rule("p.x", "prose", "field")]),
    }
    assert "sits in a genre source" in "\n".join(configured(bad, "proposal").errors)


def test_genre_cannot_redefine_common_rule():
    bad = {
        **PROPOSAL,
        "genres/proposal/prose/rules.tsv": tsv([RULE_HEAD, rule("style.y", "prose", "genre")]),
    }
    assert "already defined" in "\n".join(configured(bad, "proposal").errors)


def test_child_genre_cannot_redefine_parent_rule():
    bad = {
        **PROPOSAL,
        **TUTORIAL,
        "genres/tutorial/prose/rules.tsv": tsv(
            [RULE_HEAD, rule("proposal.aims", "prose", "genre")]
        ),
    }
    err = "\n".join(configured(bad, "tutorial").errors)
    assert "parent genre proposal" in err


def test_extends_depth_above_one_names_the_file():
    deep = {
        **PROPOSAL,
        **TUTORIAL,
        "genres/proposal/genre.toml": 'extends = "base"\n[roles]\n',
        "genres/base/genre.toml": "[roles]\n",
    }
    err = "\n".join(configured(deep, "tutorial").errors)
    assert "genres/proposal/genre.toml" in err and "one level" in err


def test_unknown_role_and_missing_parent_are_errors():
    bad = {"genres/g/genre.toml": 'extends = "ghost"\n[roles]\nmethods = ["Methods"]\n'}
    err = "\n".join(configured(bad, "g").errors)
    assert 'role "methods"' in err
    assert 'parent genre "ghost"' in err


def test_cli_resolve_role_scope(capsys, monkeypatch):
    p = tmp_tree({".academia/profile.tsv": profile([])})
    try:
        code, out, err = run_cli(
            ["resolve", "--task", "write", "--scope", "objectives"], p, capsys, monkeypatch
        )
        assert code == 0, err
        assert out.startswith("# write / objectives")
    finally:
        cleanup(p)
