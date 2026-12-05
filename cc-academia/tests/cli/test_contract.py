"""The one ``academia`` command's contract: error/fix lines, exit codes, ``--json`` on stdout alone."""

from __future__ import annotations

import json

import pytest

from academia.cli.dispatch import main
from academia.core.errors import EXIT_SOURCE, EXIT_USAGE
from conftest import extra


@pytest.fixture
def data_root(tmp_path, monkeypatch):
    monkeypatch.setenv("ACADEMIA_DATA_ROOT", str(tmp_path))
    return tmp_path


def test_a_usage_error_names_its_cause_and_its_fix(data_root, capsys):
    assert main(["read", "packets", "--topic", "no-such-topic"]) == EXIT_USAGE
    err = capsys.readouterr().err.splitlines()
    assert err[0].startswith("error: workspace not found")
    assert err[1].startswith("fix: run `academia read init <topic>`")


def test_an_external_failure_exits_3_with_its_cause(tmp_path, monkeypatch, capsys):
    pytest.importorskip(**extra("docx"))
    from academia.documents import office_pdf

    def refuse(source, pdf=None):
        raise office_pdf.OfficeError("no renderer", remedy="install LibreOffice")

    monkeypatch.setattr(office_pdf, "export_pdf", refuse)
    assert main(["docx", "pdf", str(tmp_path / "a.docx")]) == EXIT_SOURCE
    assert capsys.readouterr().err.splitlines() == [
        "error: no renderer",
        "fix: install LibreOffice",
    ]


def test_an_unexpected_exception_is_not_flattened_into_a_message(data_root, monkeypatch):
    """The catch-alls are gone: a bug surfaces as its traceback, not as a bare `error:` line."""
    from academia.read import workflow_search

    def broken(*args, **kwargs):
        raise ZeroDivisionError("a bug")

    monkeypatch.setattr(workflow_search, "repacket", broken)
    assert main(["read", "init", "Topic"]) == 0
    with pytest.raises(ZeroDivisionError):
        main(["read", "packets", "--topic", "topic"])


def test_json_output_is_the_payload_alone(data_root, capsys):
    assert main(["read", "init", "Json Topic", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["created"] is True and payload["topic"] == "Json Topic"


def test_progress_printed_under_json_goes_to_stderr(monkeypatch, capsys):
    from academia.cli import doctor

    def noisy(args):
        print("progress")
        doctor.log.emit({"ok": True})
        return 0

    monkeypatch.setattr(doctor, "run", noisy)
    assert main(["doctor", "--json"]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {"ok": True}
    assert "progress" in captured.err


def test_a_task_without_a_command_prints_its_help(capsys):
    assert main(["referee"]) == EXIT_USAGE
    assert "academia referee" in capsys.readouterr().err


def test_version_belongs_to_academia_alone(capsys):
    with pytest.raises(SystemExit) as raised:
        main(["--version"])
    assert raised.value.code == 0
    assert "cc-academia" in capsys.readouterr().out
    with pytest.raises(SystemExit) as raised:
        main(["read", "--version"])
    assert raised.value.code == 2
