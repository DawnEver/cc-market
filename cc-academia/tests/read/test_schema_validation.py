"""Data model validation tests — each workspace file's schema is a dataclass in read/models.py."""

from __future__ import annotations

import pytest

from academia.core.errors import UsageError
from academia.read.brief import validate_brief
from academia.read.models import (
    Candidate,
    PaperCard,
    ResearchBrief,
    Workspace,
    retired_fields,
)
from academia.read.schema import load_table, require_keys


def test_require_keys():
    assert require_keys({"a": 1}, "a") == []
    assert require_keys({"a": 1}, "a", "b") == ["b"]


def test_brief_validate_accepts_sample(sample_brief):
    assert validate_brief(ResearchBrief.from_dict(sample_brief)) == []


def test_brief_validate_names_each_broken_invariant():
    brief = ResearchBrief.from_dict(
        {
            "original_request": "r",
            "constraints": {"year_from": 2024, "year_to": 2020},
            "concepts": [
                {"concept_id": "c1", "role": "must", "term": "a"},
                {"concept_id": "c1", "role": "maybe", "term": "b"},
            ],
            "existing_references": {"action": "skip"},
        }
    )

    errors = "\n".join(validate_brief(brief))

    for expected in ("research_objective", "duplicate", "role", "year_from", "action"):
        assert expected in errors


def test_retired_fields_are_found_at_any_depth():
    data = {"zotero": {"group_id": "", "tags": []}, "defaults": {}}
    assert retired_fields("workspace.toml", data) == ["defaults", "zotero.group_id"]
    assert retired_fields("research_brief.toml", {"approval": {}}) == ["approval"]
    assert retired_fields("other.toml", {"approval": {}}) == []


def test_a_file_with_a_retired_field_names_the_repair(tmp_path):
    topic = tmp_path / "my-topic"
    topic.mkdir()
    path = topic / "queries.toml"
    path.write_text("[approval]\napproved = true\n", encoding="utf-8")

    with pytest.raises(UsageError) as raised:
        load_table(path)
    assert "academia read repair --topic my-topic" in raised.value.remedy


def test_models_instantiate():
    ws = Workspace(workspace_id="test", name="Test")
    assert ws.workspace_id == "test"
    assert ws.output.language == "en"

    brief = ResearchBrief(original_request="x", research_objective="y")
    assert brief.existing_references.action == "drop"

    c = Candidate(candidate_id="c1", source_provider="ieee_xplore", title="Test Paper")
    assert c.candidate_id == "c1"

    pc = PaperCard(
        candidate_id="c1",
        title="Test",
        verdict="deep-read",
        one_sentence="test",
        technical_core=["a"],
        evidence=[],
        limitations=[],
        research_use=[],
    )
    assert pc.verdict == "deep-read"
