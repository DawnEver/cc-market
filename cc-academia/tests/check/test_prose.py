"""lint-prose runner: the resolved configurations, sentence units and the lint-prose command."""

from __future__ import annotations

from academia.documents.tex import sentences
from knowledge_tree import PRESET_ID, run_cli

from .prose_configs import COMMON, FULL, PRESET, project


def test_configurations_resolve_cleanly():
    for c in (COMMON, PRESET, FULL):
        assert c.errors == []


def test_sentences_skip_floats_tokenise_cites_and_maths_with_lines_and_sections():
    s = sentences(
        "\\section{Results}\nA loss $P_s$ rises~\\cite{a}. It falls.\n\\begin{figure}\nNot prose.\n\\end{figure}\nNext line.\n"
    )
    assert [x["plain"] for x in s] == ["A loss M rises X.", "It falls.", "Next line."]
    assert [x["line"] for x in s] == [2, 2, 6]
    assert s[0]["section"] == "Results"
    assert sentences("$\\alpha\\beta$ frame holds.\n")[0]["text"] == "alpha beta frame holds."


# ---- vocabulary classes: one positive and one negative case each ----


def test_cli_finds_the_profile_from_cwd_filters_by_min_and_reports_defaults(capsys, monkeypatch):
    d = project(
        [["preset", PRESET_ID]],
        {
            "Sections/a.tex": "The noise rises with the slot opening, which excites the frame.\nThe stator, is hot in this case here.\n"
        },
    )
    code, out, _ = run_cli(["lint-prose"], d, capsys, monkeypatch)
    assert code == 1
    assert f"preset:{PRESET_ID}" in out
    assert "default used: " in out and "spelling.variant" in out
    assert "[error grammar.subject-verb-comma]" in out
    assert "sentence.relative-clause" not in out
    assert "[warn " not in run_cli(["lint-prose", "--min", "error"], d, capsys, monkeypatch)[1]
    assert run_cli(["lint-prose", "--min", "bogus"], d, capsys, monkeypatch)[0] == 2
