"""Playbooks name only what the installed plugin ships.

A skill runs in the user's project, where `.claude/agents/` is that project's folder, not ours:
agent definitions are reached as `<plugin-root>/claude-agents/<file>.md`. A `Workflow({ name: ... })`
call is only valid when the plugin ships that workflow file.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = [
    *sorted(p for d in ("skills", "claude-agents", "knowledge") for p in (ROOT / d).rglob("*.md")),
    ROOT / "README.md",
]

WORKFLOW = re.compile(r"Workflow\(\s*\{\s*name:\s*[\"']([\w-]+)[\"']")
AGENT_FILE = re.compile(r"<plugin-root>/claude-agents/([\w<>-]+)\.md")


def _shipped_workflow(name: str) -> bool:
    return any(p.stem == name for p in ROOT.rglob(f"{name}.*") if "workflows" in p.parts)


def test_no_host_project_agent_paths():
    bad = [
        f"{p.relative_to(ROOT)}" for p in DOCS if ".claude/agents/" in p.read_text(encoding="utf-8")
    ]
    assert not bad, (
        f"use <plugin-root>/claude-agents/<file>.md instead of .claude/agents/ in: {bad}"
    )


def test_workflow_calls_name_a_shipped_workflow():
    bad = [
        f"{p.relative_to(ROOT)}: {name}"
        for p in DOCS
        for name in WORKFLOW.findall(p.read_text(encoding="utf-8"))
        if not _shipped_workflow(name)
    ]
    assert not bad, f"Workflow call names a workflow the plugin does not ship: {bad}"


def test_agent_file_references_exist():
    bad = [
        f"{p.relative_to(ROOT)}: {name}"
        for p in DOCS
        for name in AGENT_FILE.findall(p.read_text(encoding="utf-8"))
        if "<" not in name and not (ROOT / "claude-agents" / f"{name}.md").exists()
    ]
    assert not bad, f"no such agent definition under claude-agents/: {bad}"


def test_agent_file_names_match_their_name_field():
    bad = [
        p.name
        for p in (ROOT / "claude-agents").glob("*.md")
        if not re.search(rf"^name:\s*{re.escape(p.stem)}\s*$", p.read_text(encoding="utf-8"), re.M)
    ]
    assert not bad, f"claude-agents file name differs from its name: field: {bad}"
