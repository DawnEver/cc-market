from academia.cli import dispatch


class ReconfigurableStream:
    def __init__(self):
        self.encodings = []

    def reconfigure(self, *, encoding):
        self.encodings.append(encoding)


def test_cli_entry_point_configures_both_output_streams_as_utf8(monkeypatch):
    stdout = ReconfigurableStream()
    stderr = ReconfigurableStream()
    monkeypatch.setattr(dispatch.sys, "stdout", stdout)
    monkeypatch.setattr(dispatch.sys, "stderr", stderr)
    monkeypatch.setattr(dispatch, "build_parser", lambda: _parser_running(lambda args: 0))

    assert dispatch.main(["anything"]) == 0

    assert stdout.encodings == ["utf-8"]
    assert stderr.encodings == ["utf-8"]


def _parser_running(handler):
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("anything")
    parser.set_defaults(handler=handler, json=False, verbose=False)
    return parser


def test_empty_argv_is_not_replaced_by_the_process_arguments(monkeypatch, capsys):
    import sys

    monkeypatch.setattr(sys, "argv", ["academia", "docx", "pdf", "missing.docx"])
    assert dispatch.main([]) == 2
    for task in ("read", "write", "review", "referee", "docx", "slides", "db"):
        assert dispatch.main([task]) == 2, task
