"""One JSON Lines reader and writer."""

from __future__ import annotations

import json

import pytest

from academia.core.jsonl import read_jsonl, write_jsonl


def test_round_trip_creates_parents_and_reports_change(tmp_path):
    path = tmp_path / "a" / "b.jsonl"
    assert write_jsonl(path, [{"x": "é"}, {"x": 2}])
    assert read_jsonl(path) == [{"x": "é"}, {"x": 2}]
    assert not write_jsonl(path, [{"x": "é"}, {"x": 2}])


def test_missing_file_is_empty(tmp_path):
    assert read_jsonl(tmp_path / "none.jsonl") == []


def test_a_bad_line_raises_unless_tolerant(tmp_path):
    path = tmp_path / "r.jsonl"
    path.write_text(json.dumps({"a": 1}) + "\n{half\n[1]\n", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        read_jsonl(path)
    assert read_jsonl(path, tolerant=True) == [{"a": 1}]
