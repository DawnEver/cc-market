"""Repair moves pre-CID ingest directories to the one canonical name."""

from __future__ import annotations

import json
from pathlib import Path

from academia.read.ingest_pipeline import ingest_output_dir
from academia.read.repair import repair_workspace


def _old_ingest(topic: Path, name: str, text: str) -> Path:
    paper = topic / "ingest" / name / "1-paper-text" / "paper.md"
    paper.parent.mkdir(parents=True)
    paper.write_text(text, encoding="utf-8")
    return paper.parent.parent


def _screening(topic: Path, *cids: str) -> None:
    path = topic / "screening" / "screening_stage1.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text(
        "".join(json.dumps({"candidate_id": c, "decision": "include"}) + "\n" for c in cids),
        encoding="utf-8",
    )


def test_ingest_output_dir_is_the_canonical_name_only(tmp_path):
    _old_ingest(tmp_path, "a-title-slug", "doi S2-abc123 appears here")

    assert ingest_output_dir(tmp_path, "S2-abc123") == tmp_path / "ingest" / "s2-abc123"


def test_repair_renames_a_title_slug_directory_to_its_canonical_name(tmp_path):
    _screening(tmp_path, "S2-abc123")
    old = _old_ingest(tmp_path, "a-title-slug", "doi S2-abc123 appears here")

    result = repair_workspace(tmp_path)

    canonical = ingest_output_dir(tmp_path, "S2-abc123")
    assert canonical.is_dir() and not old.exists()
    assert result["renamed"] == {"a-title-slug": "s2-abc123"}
    assert not (tmp_path / "ingest" / "compat_map.json").exists()


def test_repair_dry_run_renames_nothing(tmp_path):
    _screening(tmp_path, "S2-abc123")
    old = _old_ingest(tmp_path, "a-title-slug", "doi S2-abc123 appears here")

    result = repair_workspace(tmp_path, dry_run=True)

    assert old.exists()
    assert result["renamed"] == {"a-title-slug": "s2-abc123"}


def test_repair_renames_the_pre_unification_workspaces_directory_once(tmp_path):
    from academia.read.repair import migrate_layout

    review = tmp_path / "literature-review"
    (review / "workspaces" / "t").mkdir(parents=True)
    assert migrate_layout(review, dry_run=True) == [
        "[dry-run] literature-review: renamed workspaces/ to ongoing/"
    ]
    assert (review / "workspaces").is_dir()
    assert migrate_layout(review) == ["literature-review: renamed workspaces/ to ongoing/"]
    assert (review / "ongoing" / "t").is_dir() and not (review / "workspaces").exists()
    assert migrate_layout(review) == []


def test_repair_refuses_to_merge_two_layouts(tmp_path):
    import pytest

    from academia.core.errors import UsageError
    from academia.read.repair import migrate_layout

    review = tmp_path / "literature-review"
    (review / "workspaces").mkdir(parents=True)
    (review / "ongoing").mkdir()
    with pytest.raises(UsageError) as raised:
        migrate_layout(review)
    assert "workspaces" in raised.value.remedy
