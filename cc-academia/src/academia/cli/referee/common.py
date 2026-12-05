"""Helpers every referee stage shares: the clock, the store session, the sources, the profile."""

from __future__ import annotations

import argparse
from datetime import datetime

from academia.referee.profile import (
    Profile,
)
from academia.store import facts


def now_year() -> int:
    return datetime.now().year


def session(args: argparse.Namespace):
    """The facts-synced store session, unless the command was given --no-facts-sync."""
    return facts.synced_session(sync=not getattr(args, "no_facts_sync", False))


def sources(names: list[str] | None):
    from academia.sources import get_source

    chosen = names or ["openalex", "ieee", "semantic_scholar"]
    return [get_source(name) for name in chosen]


def load_profile(workspace) -> Profile:
    return Profile.from_dict(workspace.read_json(workspace.profile_path))
