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
