"""Tests for academia.read.zotero.sync."""

from __future__ import annotations

import json

import pytest

from academia.core.errors import UsageError
from academia.read.zotero import sync


def test_screening_to_sync_keeps_include_and_maybe(tmp_path):
    (tmp_path / "screening").mkdir()
    rows = [{"decision": "include"}, {"decision": "exclude"}, {"decision": "maybe"}]
    (tmp_path / "screening" / "screening_stage2.jsonl").write_text(
        "\n".join(json.dumps(r) for r in rows) + "\nnot json\n", encoding="utf-8"
    )
    assert [r["decision"] for r in sync.screening_to_sync(tmp_path)] == ["include", "maybe"]
    with pytest.raises(UsageError):
        sync.screening_to_sync(tmp_path / "none")


def test_dedup_key_prefers_a_normalised_doi():
    paper = {"doi": "https://doi.org/10.1109/TPEL.2024.1/", "title": "T"}
    assert sync._dedup_key(paper) == "doi:10.1109/tpel.2024.1"


def test_dedup_key_falls_back_to_arxiv_then_title():
    assert sync._dedup_key({"provider_raw": {"arxiv_id": "2401.1"}}) == "arxiv:2401.1"
    assert sync._dedup_key({"title": "A Title", "year": 2020}) == "title:a title|2020"
    assert sync._dedup_key({}) is None
