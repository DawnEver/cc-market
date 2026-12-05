"""documents.source.manuscript: the one rule for where a manuscript's entry file and checked files are."""

import pytest

from academia.core.errors import UsageError
from academia.documents.source import manuscript


def touch(path, text=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_main_tex_at_the_root_with_its_section_files(tmp_path):
    main = touch(tmp_path / "main.tex")
    a = touch(tmp_path / "Sections" / "1-intro.tex")
    m = manuscript(tmp_path)
    assert (m.root, m.main, m.files) == (tmp_path.resolve(), main.resolve(), [a.resolve()])


def test_main_tex_in_the_single_depth_1_subdirectory(tmp_path):
    main = touch(tmp_path / "paper" / "main.tex")
    m = manuscript(tmp_path)
    assert (m.root, m.main, m.files) == (main.parent.resolve(), main.resolve(), [main.resolve()])


def test_ambiguous_main_tex_lists_the_candidates(tmp_path):
    for d in ("a", "b"):
        touch(tmp_path / d / "main.tex")
    with pytest.raises(UsageError, match=r"(?s)multiple main\.tex.*a.*b"):
        manuscript(tmp_path)


def test_no_main_tex_keeps_the_tex_files_then_markdown(tmp_path):
    sec = touch(tmp_path / "intro.tex")
    assert manuscript(tmp_path).main is None
    assert manuscript(tmp_path).files == [sec.resolve()]
    sec.unlink()
    md = touch(tmp_path / "paper.md")
    assert manuscript(tmp_path).files == [md.resolve()]


def test_a_named_file_is_the_whole_manuscript(tmp_path):
    md = touch(tmp_path / "proposal.md")
    m = manuscript(md)
    assert (m.root, m.main, m.files) == (tmp_path.resolve(), md.resolve(), [md.resolve()])
