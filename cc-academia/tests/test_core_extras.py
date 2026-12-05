import tomllib

import pytest

from academia.core import extras, paths
from academia.core.errors import UsageError


def test_every_extra_is_declared_in_pyproject():
    project = tomllib.loads((paths.plugin_root() / "pyproject.toml").read_text(encoding="utf-8"))
    assert set(extras.MODULES) <= set(project["project"]["optional-dependencies"])


def test_require_names_the_extra_and_the_real_plugin_root(monkeypatch):
    monkeypatch.setitem(extras.MODULES, "docx", "academia_no_such_module")
    with pytest.raises(UsageError) as err:
        extras.require("docx", "academia docx")
    assert "'docx' extra" in err.value.cause
    assert err.value.remedy == f'uv sync --project "{paths.plugin_root()}" --extra docx'
    assert "<plugin-root>" not in err.value.remedy


def test_require_passes_when_the_module_is_importable(monkeypatch):
    monkeypatch.setitem(extras.MODULES, "docx", "json")
    extras.require("docx", "academia docx")
