"""A read/ refusal is a UsageError that names its door."""

from __future__ import annotations

import pytest

from academia.core.errors import UsageError


def test_unconfirmed_decomposition_names_the_ingest_command(tmp_path):
    from academia.read.ingest_pipeline import decompose_pdfs

    with pytest.raises(UsageError) as raised:
        decompose_pdfs(tmp_path / "m.json", tmp_path, confirmed_by_user=False)
    assert "academia read ingest" in raised.value.remedy


def test_unmigrated_queue_names_the_repair(tmp_path):
    import json

    from academia.read.acquire_pipeline import load_download_queue

    queue = tmp_path / "topic" / "download" / "download_queue.json"
    queue.parent.mkdir(parents=True)
    queue.write_text(
        json.dumps({"items": [{"candidate_id": "a", "approval": {"approved_by": "u"}}]})
    )
    with pytest.raises(UsageError) as raised:
        load_download_queue(queue)
    assert "academia read repair --topic topic" in raised.value.remedy
