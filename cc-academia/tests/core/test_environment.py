"""ENV-IS-READ-ONCE: core/environment.py is the only module that touches the process environment."""

import re
from pathlib import Path

import academia

SRC = Path(academia.__file__).parent
_READ = re.compile(r"\bos\.environ\b|\bgetenv\b|\bputenv\b")


def test_only_core_environment_reads_the_environment():
    offenders = [
        f"{p.relative_to(SRC).as_posix()}:{i}"
        for p in sorted(SRC.rglob("*.py"))
        if p.relative_to(SRC).as_posix() != "core/environment.py"
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
        if _READ.search(line)
    ]
    assert offenders == [], (
        "read the environment through academia.core.environment (text/path/flag): "
        + ", ".join(offenders)
    )


def test_every_env_constant_has_a_row_in_the_agents_configuration_table():
    """Each ``ENV_* = "ACADEMIA_..."`` a module declares is documented where operators look for it."""
    declared = {
        name
        for path in SRC.rglob("*.py")
        for name in re.findall(r'^ENV_\w+ = "(\w+)"', path.read_text(encoding="utf-8"), re.M)
    }
    agents = (SRC.parents[1] / "AGENTS.md").read_text(encoding="utf-8")
    section = agents.split("## Configuration layering", 1)[1].split("\n## ", 1)[0]
    rows = set(re.findall(r"^\| `(\w+)` \|", section, re.M))
    assert declared, "no ENV_* constants found"
    assert declared - rows == set(), "add a row to AGENTS.md § Configuration layering"
