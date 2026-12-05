"""Import rules of the layered architecture: dependencies point downward only.

L0 core; L1 documents, sources, store; L2 knowledge, check, figure; L3 the tasks read, write, review,
referee; L4 cli (L5 skills, agents and hooks are not Python). A module may import its own package and any
lower layer. The tasks never import each other: what they share moves down a layer. Within L2, knowledge is
the base the checks and the figure library read, so `check -> knowledge` and `figure -> knowledge` are the only
same-layer edges.
"""

from __future__ import annotations

import ast
from pathlib import Path

import academia

SRC = Path(academia.__file__).parent
LAYER = {
    "core": 0,
    "documents": 1,
    "sources": 1,
    "store": 1,
    "knowledge": 2,
    "check": 2,
    "figure": 2,
    "read": 3,
    "write": 3,
    "review": 3,
    "referee": 3,
    "cli": 4,
}
SIDEWAYS = {("check", "knowledge"), ("figure", "knowledge")}


def _imports(path: Path) -> list[tuple[int, str]]:
    """(line, top-level academia package) of every import in a module, including function-level ones."""
    out = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names = (
                [node.module]
                if node.module != "academia"
                else [f"academia.{a.name}" for a in node.names]
            )
        else:
            continue
        for name in names:
            parts = name.split(".")
            if parts[0] == "academia" and len(parts) > 1 and parts[1] in LAYER:
                out.append((node.lineno, parts[1]))
    return out


def test_every_package_has_a_layer():
    packages = {p.name for p in SRC.iterdir() if p.is_dir() and (p / "__init__.py").exists()}
    assert packages <= set(LAYER), f"packages without a layer: {sorted(packages - set(LAYER))}"


def test_dependencies_point_downward_only():
    violations = []
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC)
        if len(rel.parts) < 2:
            continue  # academia/__init__.py: version only
        source = rel.parts[0]
        for line, target in _imports(path):
            if target == source or LAYER[target] < LAYER[source] or (source, target) in SIDEWAYS:
                continue
            kind = (
                "task imports a task"
                if LAYER[source] == LAYER[target] == 3
                else "upward or sideways"
            )
            violations.append(
                f"{rel.as_posix()}:{line}: {source} (L{LAYER[source]}) -> {target} (L{LAYER[target]}): {kind}"
            )
    assert violations == [], "\n".join(violations)


def test_referee_holds_no_sql():
    """The referee task reads and writes the store only through the store table modules (store/*_store.py)."""
    offenders = [
        f"{path.relative_to(SRC).as_posix()}:{number}"
        for path in sorted((SRC / "referee").rglob("*.py"))
        for number, text in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if ".execute(" in text
    ]
    assert offenders == [], "move each query into a named store/*_store.py function: " + ", ".join(
        offenders
    )


def test_knowledge_resolve_is_a_library():
    """Argument parsing and printing live in cli/write.py, not in the knowledge layer."""
    for f in (SRC / "knowledge").glob("*.py"):
        text = f.read_text(encoding="utf-8")
        assert "print(" not in text and "argparse" not in text and "def run" not in text, f.name


def _module_imports(path: Path) -> list[tuple[int, str]]:
    """(line, dotted academia module) of every absolute import in a module, function-level ones included."""
    out = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            out += [(node.lineno, a.name) for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            out += [(node.lineno, f"{node.module}.{a.name}") for a in node.names]
    return [(line, name) for line, name in out if name.startswith("academia.")]


def _module(path: Path) -> str:
    rel = path.relative_to(SRC.parent).with_suffix("")
    parts = rel.parts[:-1] if rel.name == "__init__" else rel.parts
    return ".".join(parts)


#: Shared bases inside a package, which the modules beside them build on and so never import upward.
#: Each maps to the academia modules (prefixes) it may not import, and the edges that are allowed anyway.
INNER = {
    "academia.documents.ooxml": ("academia.documents.", ()),
    "academia.documents.omml": (
        "academia.documents.",
        ("academia.documents.ooxml",),
    ),
    "academia.documents.sentences": ("academia.documents.", ()),
    "academia.documents.bibtex": ("academia.documents.", ()),
    # Word automation is the .docx route to PDF, so the PDF export drives it through docx.word.
    "academia.documents.office_pdf": (
        "academia.documents.",
        ("academia.documents.docx.word",),
    ),
    "academia.core.jsonl": ("academia.", ()),
    "academia.core.extras": ("academia.", ("academia.core.paths", "academia.core.errors")),
    "academia.cli.common": ("academia.cli.", ()),
}


def test_each_shared_base_module_is_scanned():
    modules = {_module(p) for p in SRC.rglob("*.py")}
    assert set(INNER) <= modules, sorted(set(INNER) - modules)


def test_shared_base_modules_import_nothing_above_them():
    violations = []
    for path in sorted(SRC.rglob("*.py")):
        name = _module(path)
        if name not in INNER:
            continue
        banned, allowed = INNER[name]
        for line, target in _module_imports(path):
            if target.startswith(banned) and not target.startswith(allowed or ("\0",)):
                violations.append(f"{name}:{line} -> {target}")
    assert violations == [], "\n".join(violations)


def test_office_formats_do_not_import_each_other():
    """docx and slides share documents.ooxml/omml/office_pdf; neither reaches into the other."""
    violations = [
        f"{_module(path)}:{line} -> {target}"
        for a, b in (("docx", "slides"), ("slides", "docx"))
        for path in sorted((SRC / "documents" / a).rglob("*.py"))
        for line, target in _module_imports(path)
        if target.startswith(f"academia.documents.{b}")
    ]
    assert violations == [], "\n".join(violations)


def _within_task(module: str, target: str) -> bool:
    """True when *target* lies in the same ``academia.cli.<task>`` package as *module*."""
    task = ".".join(module.split(".")[:3])
    return target == task or target.startswith(task + ".")


def test_cli_task_modules_share_only_cli_common():
    """A task's CLI module (or package) builds on cli.common and its own package; only dispatch
    (and the package entry) gathers tasks."""
    gatherers = {"academia.cli", "academia.cli.dispatch"}
    violations = [
        f"{_module(path)}:{line} -> {target}"
        for path in sorted((SRC / "cli").rglob("*.py"))
        if _module(path) not in gatherers
        for line, target in _module_imports(path)
        if target.startswith("academia.cli")
        and not target.startswith("academia.cli.common")
        and not _within_task(_module(path), target)
    ]
    assert violations == [], "\n".join(violations)
