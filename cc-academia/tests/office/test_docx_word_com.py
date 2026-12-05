"""Word COM automation runs in its own Word process and never closes the user's Word."""

from __future__ import annotations

import sys
import types

import pytest

from academia.documents import office_pdf
from academia.documents.docx import compare


class FakeDoc:
    def __init__(self, word, path):
        self.word, self.path, self.closed = word, path, False

    def SaveAs(self, path, FileFormat=None):
        self.word.saved.append(path)

    SaveAs2 = SaveAs

    def Close(self, save):
        self.closed = True


class FakeWord:
    def __init__(self, fail_on=None):
        self.fail_on, self.opened, self.saved, self.quit = fail_on, [], [], False
        self.Documents = self

    def Open(self, path, ReadOnly=False):
        if self.fail_on and path.endswith(self.fail_on):
            raise OSError("cannot open")
        doc = FakeDoc(self, path)
        self.opened.append(doc)
        return doc

    def CompareDocuments(self, *args):
        doc = FakeDoc(self, "result")
        self.opened.append(doc)
        return doc

    def Quit(self):
        self.quit = True


@pytest.fixture
def com(monkeypatch):
    calls = {"words": []}

    def dispatch_ex(name):
        assert name == "Word.Application"
        word = FakeWord(calls.get("fail_on"))
        calls["words"].append(word)
        return word

    def dispatch(name):
        raise AssertionError("Dispatch attaches to the user's running Word; use DispatchEx")

    client = types.SimpleNamespace(DispatchEx=dispatch_ex, Dispatch=dispatch)
    package = types.ModuleType("win32com")
    package.client = client
    monkeypatch.setitem(sys.modules, "win32com", package)
    monkeypatch.setitem(sys.modules, "win32com.client", client)
    return calls


def test_pdf_uses_its_own_word_process(com, tmp_path, monkeypatch):
    monkeypatch.setattr(office_pdf.platform, "system", lambda: "Windows")
    with pytest.raises(office_pdf.OfficeError, match="produced no file"):  # the fake writes nothing
        office_pdf.export_pdf(tmp_path / "a.docx", tmp_path / "a.pdf")
    (word,) = com["words"]
    assert word.saved == [str((tmp_path / "a.pdf").resolve())] and word.quit
    assert all(d.closed for d in word.opened)


def test_compare_uses_its_own_word_process_and_closes_every_document(com, tmp_path):
    compare.compare(str(tmp_path / "o.docx"), str(tmp_path / "r.docx"), str(tmp_path / "x.docx"))
    (word,) = com["words"]
    assert len(word.opened) == 3 and all(d.closed for d in word.opened) and word.quit


def test_compare_names_the_file_it_cannot_open_and_closes_the_other(com, tmp_path):
    com["fail_on"] = "r.docx"
    with pytest.raises(OSError, match=r"r\.docx"):
        compare.compare(
            str(tmp_path / "o.docx"), str(tmp_path / "r.docx"), str(tmp_path / "x.docx")
        )
    (word,) = com["words"]
    assert [d.closed for d in word.opened] == [True] and word.quit
