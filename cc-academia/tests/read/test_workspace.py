"""Literature-review workspace logic lives in read/, not in the CLI: creating and finding a topic
workspace, repairing stale screening output, and choosing what syncs to Zotero."""

from __future__ import annotations

import json

import pytest

from academia.core.errors import UsageError
from academia.read import workspace
from academia.read.zotero import zotero, zotero_maintenance


@pytest.fixture()
def ongoing(tmp_path, monkeypatch):
    monkeypatch.setattr(workspace, "ongoing_root", lambda kind: tmp_path / "ongoing" / kind)
    monkeypatch.setattr(workspace, "legacy_workspaces_root", lambda kind: None)
    return tmp_path / "ongoing" / "literature-review"


def test_create_workspace_then_find_it(ongoing):
    path, created = workspace.create_workspace("Hairpin Windings!", language="en")
    assert created and path == ongoing / "hairpin-windings"
    assert 'collection_name = "hairpin-windings"' in (path / "workspace.toml").read_text("utf-8")
    assert (path / "screening").is_dir()
    assert workspace.create_workspace("Hairpin Windings!", language="en") == (path, False)
    assert workspace.topic_dir("hairpin-windings") == path


def test_topic_dir_names_the_door_when_missing(ongoing):
    with pytest.raises(UsageError) as raised:
        workspace.topic_dir("absent")
    assert "academia read init" in raised.value.remedy


def test_repair_hoists_a_stage1_file_left_inside_a_directory(tmp_path):
    from academia.read.repair import migrate_files

    nested = tmp_path / "screening" / "screening_stage1.jsonl" / "screening_stage1.jsonl"
    nested.parent.mkdir(parents=True)
    nested.write_text("{}\n", encoding="utf-8")
    assert migrate_files(tmp_path)
    assert (tmp_path / "screening" / "screening_stage1.jsonl").is_file()
    assert migrate_files(tmp_path) == []


def test_screening_to_sync_keeps_include_and_maybe(tmp_path):
    (tmp_path / "screening").mkdir()
    rows = [{"decision": "include"}, {"decision": "exclude"}, {"decision": "maybe"}]
    (tmp_path / "screening" / "screening_stage2.jsonl").write_text(
        "\n".join(json.dumps(r) for r in rows) + "\nnot json\n", encoding="utf-8"
    )
    assert [r["decision"] for r in zotero.screening_to_sync(tmp_path)] == ["include", "maybe"]
    with pytest.raises(UsageError):
        zotero.screening_to_sync(tmp_path / "none")


def test_workspace_zotero_settings(tmp_path):
    assert zotero_maintenance.workspace_zotero(tmp_path)["collection_name"] == ""
    (tmp_path / "workspace.toml").write_text('[zotero]\ncollection_name = "c"\n', "utf-8")
    assert zotero_maintenance.workspace_zotero(tmp_path) == {
        "collection_key": "",
        "collection_name": "c",
        "tags": [],
    }
