"""A read/ refusal is a UsageError that names its door."""

from __future__ import annotations

import pytest

from academia.core.errors import UsageError


def test_unconfirmed_decomposition_names_the_ingest_command(tmp_path):
    from academia.read.ingest_pipeline import decompose_pdfs

    with pytest.raises(UsageError) as raised:
        decompose_pdfs(tmp_path / "m.json", tmp_path, confirmed_by_user=False)
    assert "academia read ingest" in raised.value.remedy


def test_missing_approver_names_the_flag(tmp_path):
    from academia.read.acquire_pipeline import approve_download_queue

    with pytest.raises(UsageError) as raised:
        approve_download_queue(tmp_path / "q.json", ["a"], approved_by=" ")
    assert "--approved-by" in raised.value.remedy
