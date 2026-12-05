"""Tests for academia.read.zotero.registry."""

from __future__ import annotations

from academia.read.zotero import registry


def test_registry_round_trips_and_upserts_by_candidate_id(tmp_path):
    assert registry.load_registry(tmp_path) == []
    entries = registry.upsert_registry([], {"candidate_id": "c1", "zotero_key": "K1"})
    entries = registry.upsert_registry(entries, {"candidate_id": "c1", "zotero_key": "K2"})
    entries = registry.upsert_registry(entries, {"candidate_id": "c2", "pdf_attached": True})
    registry.save_registry(tmp_path, entries)

    loaded = registry.load_registry(tmp_path)
    assert loaded == entries
    assert registry.find_in_registry(loaded, "c1")["zotero_key"] == "K2"
    assert registry.find_in_registry(loaded, "missing") is None


def test_registry_summary_counts_and_skips_bad_lines(tmp_path):
    registry.registry_path(tmp_path).write_text(
        '{"candidate_id": "a", "pdf_attached": true}\nnot json\n{"candidate_id": "b"}\n',
        encoding="utf-8",
    )
    summary = registry.registry_summary(tmp_path)
    assert summary["total_synced"] == 2
    assert summary["pdf_attached"] == 1
    assert summary["notes_synced"] == 0
