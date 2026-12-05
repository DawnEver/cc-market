"""The playbooks and the one ``academia`` CLI agree.

Every command the parser offers is documented somewhere a skill can read it, and every
``academia <task> <command> ...`` a skill document writes parses. A renamed or removed command
fails here, not in a user's session.
"""

from __future__ import annotations

import argparse
import functools
import re
import shlex
from pathlib import Path

import pytest

from academia.cli.dispatch import build_parser

PLUGIN = Path(__file__).resolve().parents[2]
DOCS = sorted(
    [
        *PLUGIN.glob("skills/**/*.md"),
        *PLUGIN.glob("claude-agents/*.md"),
        PLUGIN / "README.md",
    ]
)
SKILL_DOCS = [p for p in DOCS if "skills" in p.parts]


def _subparsers(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return dict(action.choices)
    return {}


parser = functools.cache(build_parser)


@functools.cache
def commands() -> list[tuple[str, ...]]:
    """Every runnable command: (task,) for a leaf task, else (task, command)."""
    found = []
    for task, task_parser in _subparsers(parser()).items():
        children = _subparsers(task_parser)
        found += [(task, name) for name in children] if children else [(task,)]
    return found


def leaf(path: tuple[str, ...]) -> argparse.ArgumentParser:
    found = parser()
    for name in path:
        found = _subparsers(found)[name]
    return found


@pytest.mark.parametrize("path", commands(), ids=" ".join)
def test_every_command_takes_the_common_flags(path):
    options = {o for a in leaf(path)._actions for o in a.option_strings}
    assert {"--json", "-v", "--verbose"} <= options


@pytest.mark.parametrize("path", commands(), ids=" ".join)
def test_every_command_appears_in_the_skill_docs(path):
    text = "\n".join(p.read_text(encoding="utf-8") for p in SKILL_DOCS)
    assert re.search(r"academia " + r"\s+".join(map(re.escape, path)) + r"(?![\w-])", text), (
        f"`academia {' '.join(path)}` is in no skills/**/*.md"
    )


#: ``academia <task> ...`` inside a code span or a fenced block, up to its end.
_INVOCATION = re.compile(
    r"(?<![\w-])academia ((?:read|write|review|referee|docx|slides|doctor|db)\b[^`\n]*)"
)


def _example_argv(text: str) -> list[str]:
    """A doc invocation as argv: optional ``[...]`` dropped, ``a|b`` -> a, ``<x>`` -> 1."""
    text = re.split(r"\s#|\s&&|\s\||;|\s->\s|\s→\s|\s—\s|\s\(", text)[0]
    while re.search(r"\[[^\[\]]*\]", text):
        text = re.sub(r"\[[^\[\]]*\]", "", text)
    text = text.replace("...", "").replace("…", "")
    text = re.sub(r"<[^<>]*>", "1", text)
    text = re.sub(r"(\S+?)\|\S+", r"\1", text)
    return shlex.split(text, posix=True)


def invocations() -> list[tuple[str, str]]:
    found = []
    for path in DOCS:
        text = re.sub(r"\\\n\s*", " ", path.read_text(encoding="utf-8"))  # join continued lines
        for line in text.splitlines():
            for match in _INVOCATION.finditer(line):
                found.append((f"{path.relative_to(PLUGIN).as_posix()}", match.group(1).strip()))
    return found


def test_the_docs_invoke_the_cli():
    assert len(invocations()) > 50


@pytest.mark.parametrize(("doc", "invocation"), invocations())
def test_every_doc_invocation_parses(doc, invocation):
    argv = _example_argv(invocation)
    if len(argv) > 1 and argv[1] == "1":
        return  # `academia <task> <command>`: the form, not a command
    if len(argv) <= 2:  # a mention of a task or command: it must exist
        named = {path[: len(argv)] for path in commands()}
        assert tuple(argv) in named, f"{doc}: `academia {invocation}` names no command"
        return
    try:
        args = parser().parse_args(argv)
    except SystemExit as error:  # pragma: no cover - the message is the failure
        pytest.fail(f"{doc}: `academia {invocation}` does not parse ({error})")
    assert getattr(args, "handler", None) is not None, f"{doc}: `academia {invocation}`"
