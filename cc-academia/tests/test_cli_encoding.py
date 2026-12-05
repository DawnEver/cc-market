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
    monkeypatch.setattr(dispatch, "_dispatch", lambda *args: 0)

    assert dispatch.referee_main(["status"]) == 0

    assert stdout.encodings == ["utf-8"]
    assert stderr.encodings == ["utf-8"]


def test_empty_argv_is_not_replaced_by_the_process_arguments(monkeypatch, capsys):
    import sys

    from academia import cli

    monkeypatch.setattr(sys, "argv", ["academia-docx", "pdf", "missing.docx"])
    for main in (
        cli.main,
        cli.read_main,
        cli.review_main,
        cli.write_main,
        cli.docx_main,
        cli.slides_main,
        cli.referee_main,
    ):
        assert main([]) == 2, main.__name__
