"""check/* is a library: each check takes a resolved configuration and files and returns its result; the
argparse namespace, project discovery, printing, JSON and exit codes belong to cli/write.py."""

from __future__ import annotations

import inspect

import pytest

from academia.check import numbers, pages, prose, table, words
from academia.knowledge.resolve import resolve
from knowledge_tree import cleanup, profile, tmp_tree


def test_no_check_module_takes_an_argparse_namespace_or_prints():
    for module in (numbers, pages, prose, table, words):
        src = inspect.getsource(module)
        assert "def run(" not in src, module.__name__
        assert "print(" not in src, module.__name__
        assert "argparse" not in src, module.__name__


def test_lint_files_returns_hits_filtered_by_severity(capsys):
    d = tmp_tree(
        {".academia/profile.tsv": profile([]), "Sections/a.tex": "The loss is very large.\n"}
    )
    try:
        cfg = resolve(d)
        files = [d / "Sections/a.tex"]
        everything = prose.lint_files(cfg, files, "info")
        assert set(everything) == {"defaults", "skipped", "formats", "hits"}
        errors = prose.lint_files(cfg, files, "error")["hits"]
        assert all(h["severity"] == "error" for h in errors)
        assert len(errors) <= len(everything["hits"])
        assert capsys.readouterr().out == ""
    finally:
        cleanup(d)


def test_lint_table_files_returns_hits_and_defaults():
    d = tmp_tree({".academia/profile.tsv": profile([])})
    try:
        f = d / "t.tex"
        f.write_text("\\begin{tabular}{ll}\nTemp. & 20 C/40 C \\\\\n\\end{tabular}\n", "utf-8")
        res = table.lint_table_files(resolve(d), [f])
        assert set(res) == {"defaults", "hits"} and res["hits"]
    finally:
        cleanup(d)


def test_check_project_without_registry_raises():
    d = tmp_tree({".academia/profile.tsv": profile([])})
    try:
        with pytest.raises(FileNotFoundError, match=r"numbers.tsv"):
            numbers.check_project(d, [])
    finally:
        cleanup(d)


def test_page_budget_returns_the_report():
    d = tmp_tree({".academia/profile.tsv": profile([])})
    try:
        (d / "main.pdf").write_bytes(b"%PDF-1.5\n1 0 obj << /Type /Page >> endobj\n%%EOF\n")
        res = pages.page_budget(resolve(d), d / "main.pdf")
        assert res["pages"] == 1 and res["over"] is False and res["staleAgainst"] is None
    finally:
        cleanup(d)


def test_count_words_markdown_and_missing_file(tmp_path):
    md = tmp_path / "m.md"
    md.write_text("# Intro\n\nOne two three.\n", encoding="utf-8")
    res = words.count_words(md, "texcount")
    assert res["main"] == "m.md" and res["total"] == 3
    with pytest.raises(FileNotFoundError):
        words.count_words(tmp_path / "none.md", "texcount")
