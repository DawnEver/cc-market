"""A query plan carries one approval hash."""

from __future__ import annotations

import hashlib
import json

import pytest

from academia.core.errors import UsageError
from academia.read.query import query_plan_sha256, require_approved_plan


def _plan() -> dict:
    return {"queries": [{"id": "q1", "query": "hairpin winding"}]}


def test_the_current_hash_is_accepted():
    plan = _plan()
    plan["approval"] = {"approved": True, "queries_sha256": query_plan_sha256(plan)}

    require_approved_plan(plan)


def test_a_pre_brief_hash_is_refused_and_names_confirm_queries():
    plan = _plan()
    old = json.dumps(plan["queries"], sort_keys=True, separators=(",", ":"))
    plan["approval"] = {
        "approved": True,
        "queries_sha256": hashlib.sha256(old.encode()).hexdigest(),
    }

    with pytest.raises(UsageError, match="confirm-queries"):
        require_approved_plan(plan)
