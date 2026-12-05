"""Tests for academia.read.zotero.cayw."""

from __future__ import annotations

from academia.core.errors import SourceError
from academia.core.http import Response
from academia.read.zotero import cayw


def test_paper_to_bibtex_carries_the_fields_present():
    bib = cayw.paper_to_bibtex(
        {"title": "T", "authors": ["A One", "B Two"], "year": 2024, "doi": "10.1/x"}, "one2024"
    )
    assert bib.startswith("@article{one2024,")
    assert "author = {A One and B Two}" in bib
    assert "doi = {10.1/x}" in bib
    assert "journal" not in bib


def test_cayw_import_reports_failure_as_false(monkeypatch):
    def refused(*args, **kwargs):
        raise SourceError("network_error: refused", "zotero-cayw", remedy="start Zotero")

    monkeypatch.setattr(cayw, "request", refused)
    assert cayw.cayw_import("@article{x,}") is False
    assert cayw.cayw_available() is False


def test_cayw_available_on_any_http_answer(monkeypatch):
    monkeypatch.setattr(cayw, "request", lambda *a, **k: Response(405, b"", "", ""))
    assert cayw.cayw_available() is True
    assert cayw.cayw_import("@article{x,}") is True
