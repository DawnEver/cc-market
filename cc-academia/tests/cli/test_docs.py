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


# ------------------------------------------- named scripts and modules exist

#: Docs that name code: every skill playbook, the README, AGENTS.md and the
#: changelog's Unreleased section.
NAMING_DOCS = sorted([*PLUGIN.glob("skills/**/*.md"), PLUGIN / "README.md", PLUGIN / "AGENTS.md"])
SCRIPT = re.compile(r"`([^`\s]*?[\w-]+\.py)\b")
MODULE = re.compile(r"\bacademia(?:\.[A-Za-z_]\w*)+")
#: A changelog line that says a file went away names a file that no longer exists.
RETIRED = re.compile(r"\b(gone|becomes|split into|removed|renamed|replaced|retired|deleted)\b")
CODE_ROOTS = (PLUGIN, PLUGIN / "src", PLUGIN / "src" / "academia")


def _unreleased() -> str:
    text = (PLUGIN / "CHANGELOG.md").read_text(encoding="utf-8")
    match = re.search(r"^## \[Unreleased\]\n(.*?)(?=^## \[|\Z)", text, re.S | re.M)
    return match.group(1) if match else ""


def _naming_lines() -> list[tuple[str, str]]:
    lines = [
        (doc.relative_to(PLUGIN).as_posix(), line)
        for doc in NAMING_DOCS
        for line in doc.read_text(encoding="utf-8").splitlines()
    ]
    lines += [
        ("CHANGELOG.md", line) for line in _unreleased().splitlines() if not RETIRED.search(line)
    ]
    return lines


@functools.cache
def _script_names() -> frozenset[str]:
    return frozenset(
        p.name for p in PLUGIN.rglob("*.py") if not {".venv", "__pycache__"} & set(p.parts)
    )


def _script_exists(name: str) -> bool:
    if "/" in name:
        return any((root / name).is_file() for root in CODE_ROOTS)
    return name in _script_names()


def _module_exists(dotted: str) -> bool:
    """A package, a module, or one top-level name defined in a module."""
    path = PLUGIN / "src"
    parts = dotted.split(".")
    while parts and (path / parts[0]).is_dir():
        path = path / parts.pop(0)
    if not parts:
        return True
    if (path / f"{parts[0]}.py").is_file():
        path = path / f"{parts.pop(0)}.py"
    elif path.is_dir():
        path = path / "__init__.py"
    if not parts:
        return True
    if len(parts) > 1 or not path.is_file():
        return False
    pattern = rf"^(?:def|class)\s+{parts[0]}\b|^{parts[0]}\s*[:=]"
    return re.search(pattern, path.read_text(encoding="utf-8"), re.M) is not None


def test_every_named_script_and_module_exists():
    """A doc that names ``foo.py`` or ``academia.x.y`` points at code that is there.

    A rename that leaves a playbook pointing at the old file sends the agent
    reading it to a path that does not exist.
    """
    missing = sorted(
        {
            f"{doc}: {name}"
            for doc, line in _naming_lines()
            for name in [m.group(1) for m in SCRIPT.finditer(line)]
            if not _script_exists(name)
        }
        | {
            f"{doc}: {name}"
            for doc, line in _naming_lines()
            for name in [m.group(0) for m in MODULE.finditer(line)]
            if not _module_exists(name)
        }
    )
    assert not missing, "docs name code that does not exist:\n" + "\n".join(missing)
