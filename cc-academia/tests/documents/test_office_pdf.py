"""documents.office_pdf: one Office -> PDF ladder for Word and PowerPoint."""

import subprocess
from pathlib import Path

import pytest

from academia.documents import office_pdf


@pytest.fixture
def calls(monkeypatch):
    seen = []

    def record(name):
        def fake(source, pdf, *app):
            seen.append((name, source.suffix, *(a.name for a in app)))
            pdf.write_bytes(b"%PDF")

        return fake

    for name in (
        "_export_mac",
        "_export_word_windows",
        "_export_powerpoint_windows",
        "_export_soffice",
    ):
        monkeypatch.setattr(office_pdf, name, record(name))
    return seen


@pytest.mark.parametrize(
    ("system", "mac_app", "suffix", "route"),
    [
        ("Darwin", True, ".docx", ("_export_mac", ".docx", "Microsoft Word")),
        ("Darwin", True, ".pptx", ("_export_mac", ".pptx", "Microsoft PowerPoint")),
        ("Darwin", False, ".docx", ("_export_soffice", ".docx")),
        ("Windows", False, ".docx", ("_export_word_windows", ".docx")),
        ("Windows", False, ".pptx", ("_export_powerpoint_windows", ".pptx")),
        ("Linux", False, ".docx", ("_export_soffice", ".docx")),
    ],
)
def test_ladder_picks_the_backend_by_platform_and_format(
    calls, monkeypatch, tmp_path, system, mac_app, suffix, route
):
    monkeypatch.setattr(office_pdf.platform, "system", lambda: system)
    monkeypatch.setattr(
        office_pdf.App,
        "mac_path",
        property(lambda self: Path(".") if mac_app else tmp_path / "none"),
    )
    out = office_pdf.export_pdf(tmp_path / f"a{suffix}")
    assert calls == [route]
    assert out == (tmp_path / "a.pdf").resolve()


def test_unknown_format_is_refused(tmp_path):
    with pytest.raises(office_pdf.OfficeError, match=r"\.docx or \.pptx"):
        office_pdf.export_pdf(tmp_path / "a.odt")


def test_soffice_converts_into_the_target_directory(monkeypatch, tmp_path):
    ran = []
    monkeypatch.setattr(office_pdf.shutil, "which", lambda name: "/usr/bin/soffice")

    def run(cmd, **kw):
        ran.append(cmd)
        (tmp_path / "a.pdf").write_bytes(b"%PDF")
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(office_pdf.subprocess, "run", run)
    office_pdf._export_soffice(tmp_path / "a.docx", tmp_path / "renamed.pdf")
    assert ran[0][:4] == ["/usr/bin/soffice", "--headless", "--convert-to", "pdf"]
    assert (tmp_path / "renamed.pdf").exists()


def test_no_renderer_names_the_remedy(monkeypatch, tmp_path):
    monkeypatch.setattr(office_pdf.shutil, "which", lambda name: None)
    with pytest.raises(office_pdf.OfficeError) as caught:
        office_pdf._export_soffice(tmp_path / "a.docx", tmp_path / "a.pdf")
    assert "LibreOffice" in caught.value.remedy
