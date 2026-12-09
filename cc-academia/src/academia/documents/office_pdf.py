"""Office document -> PDF through the Office application that owns the format (the renderer of record),
for Word (.docx) and PowerPoint (.pptx) alike. One backend ladder:

- macOS with the app installed: AppleScript. Office apps are sandboxed -- they cannot read /tmp or most
  paths without a user prompt, and scripted `open` fails with -9074 -- so the file is staged inside the
  app's own container, opened with `open -a`, saved as PDF via an HFS path, copied back, and the staging
  directory removed.
- Windows: COM (pywin32), read-only and windowless. Word runs in a private process (`DispatchEx`, quit
  afterwards) so the user's open Word is never touched; PowerPoint is single-instance, so the deck is
  opened without a window and closed, and PowerPoint itself is left running.
- Elsewhere: LibreOffice `soffice --headless` as a best-effort fallback.

On demand only: not part of any edit loop.
"""

import contextlib
import os
import platform
import shutil
import subprocess
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from academia.core.errors import ExternalError

OPEN_TIMEOUT = 90
SAVE_TIMEOUT = 180


class OfficeError(ExternalError):
    """The Office renderer is missing or failed; the message names the remedy."""


@dataclass(frozen=True)
class App:
    """How one Office application is driven on macOS (name, sandbox container, AppleScript dialect)."""

    name: str  # "Microsoft Word"
    bundle: str  # sandbox container id
    collection: str  # AppleScript collection of open files
    save_pdf: str  # AppleScript: save item `d` as PDF to HFS path {hfs}

    @property
    def mac_path(self) -> Path:
        return Path("/Applications") / f"{self.name}.app"

    @property
    def staging(self) -> Path:
        return Path.home() / f"Library/Containers/{self.bundle}/Data/tmp/academia-office"


APPS = {
    "word": App(
        "Microsoft Word",
        "com.microsoft.Word",
        "documents",
        "save as d file name ({hfs}) file format format PDF",
    ),
    "powerpoint": App(
        "Microsoft PowerPoint",
        "com.microsoft.Powerpoint",
        "presentations",
        "save d in ({hfs}) as save as PDF",
    ),
}
_APP_OF_SUFFIX = {".docx": "word", ".doc": "word", ".pptx": "powerpoint", ".ppt": "powerpoint"}


def export_pdf(source, pdf=None):
    """Export `source` (.docx or .pptx) to `pdf` (default: beside it). Returns the PDF path."""
    source = Path(source).resolve()
    app = _APP_OF_SUFFIX.get(source.suffix.lower())
    if app is None:
        raise OfficeError(
            f"{source.name}: not a .docx or .pptx", remedy="pass a .docx or .pptx file"
        )
    pdf = Path(pdf).resolve() if pdf else source.with_suffix(".pdf")
    pdf.parent.mkdir(parents=True, exist_ok=True)
    system = platform.system()
    try:
        if system == "Darwin" and APPS[app].mac_path.exists():
            _export_mac(source, pdf, APPS[app])
        elif system == "Windows":
            (_export_word_windows if app == "word" else _export_powerpoint_windows)(source, pdf)
        else:
            _export_soffice(source, pdf)
    except subprocess.SubprocessError as error:
        raise OfficeError(
            f"{source.name}: PDF export failed: {error}",
            remedy="close the file in Word/PowerPoint, check it opens there, then retry",
        ) from error
    if not pdf.exists():
        raise OfficeError(
            f"export produced no file: {pdf}",
            remedy="check the output directory is writable, then retry the export",
        )
    return pdf


# ------------------------------------------------------------------ macOS


def _tool(name):
    """The full path of the macOS command-line tool `name`, refusing when it is not on PATH."""
    exe = shutil.which(name)
    if exe is None:
        raise OfficeError(
            f"{name} not found on PATH: the macOS Office export drives Word/PowerPoint through it",
            remedy=f"restore /usr/bin on PATH so {name} resolves, then retry",
        )
    return exe


def osascript(script, timeout=SAVE_TIMEOUT):
    r = subprocess.run(
        [_tool("osascript"), "-e", script], capture_output=True, text=True, timeout=timeout
    )
    if r.returncode:
        raise OfficeError(
            r.stderr.strip() or "osascript failed",
            remedy="allow the terminal to control Word/PowerPoint in System Settings > "
            "Privacy & Security > Automation, then retry",
        )
    return r.stdout.strip()


def _as_str(s):
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _wait_for(predicate, timeout, what):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return
        time.sleep(0.5)
    raise OfficeError(
        f"timed out waiting for {what}",
        remedy="dismiss any open dialog in the Office app, close the document, then retry",
    )


def _stable_file(path):
    if not path.exists() or path.stat().st_size == 0:
        return False
    size = path.stat().st_size
    time.sleep(0.5)
    return path.stat().st_size == size


def _export_mac(source, pdf, app):
    token = uuid.uuid4().hex[:8]
    staged = None
    stage = app.staging / token
    stage.mkdir(parents=True, exist_ok=True)
    tell = f'tell application "{app.name}"'
    try:
        # unique file name: Office identifies open files by name only
        staged = stage / f"{source.stem}-{token}{source.suffix}"
        staged_pdf = stage / (source.stem + ".pdf")
        shutil.copy2(source, staged)
        subprocess.run([_tool("open"), "-g", "-a", app.name, str(staged)], check=True)
        name = _as_str(staged.name)
        _wait_for(
            lambda: staged.name in osascript(f"{tell} to get name of {app.collection}", 30),
            OPEN_TIMEOUT,
            f"{app.name} to open {staged.name}",
        )
        hfs = f"(POSIX file {_as_str(staged_pdf)}) as text"
        osascript(f"""{tell}
    set d to missing value
    repeat with i from 1 to count of {app.collection}
        if name of item i of {app.collection} is {name} then set d to item i of {app.collection}
    end repeat
    if d is missing value then error "not open: " & {name}
    {app.save_pdf.format(hfs=hfs)}
    close d saving no
end tell""")
        _wait_for(lambda: _stable_file(staged_pdf), SAVE_TIMEOUT, "the PDF to be written")
        shutil.copy2(staged_pdf, pdf)
    finally:
        if staged is not None:  # never leave the app holding a file we are about to delete
            with contextlib.suppress(OfficeError, subprocess.SubprocessError):
                osascript(
                    f"""{tell}
    repeat with i from (count of {app.collection}) to 1 by -1
        if name of item i of {app.collection} is {_as_str(staged.name)} then close item i of {app.collection} saving no
    end repeat
end tell""",
                    30,
                )
        shutil.rmtree(stage, ignore_errors=True)


# ---------------------------------------------------------------- Windows


def win32_client():
    try:
        import win32com.client  # type: ignore
    except ImportError as e:  # pragma: no cover
        raise OfficeError(
            "pywin32 is not installed", remedy="install it: uv pip install pywin32"
        ) from e
    return win32com.client


def _export_word_windows(source, pdf):
    from academia.documents.docx.word import close_quietly, open_read_only, private_word

    with private_word() as word:
        doc = open_read_only(word, str(source))
        try:
            doc.SaveAs(str(pdf), FileFormat=17)  # wdFormatPDF
        finally:
            close_quietly(doc)


def _export_powerpoint_windows(source, pdf):
    app = win32_client().Dispatch("PowerPoint.Application")
    pres = app.Presentations.Open(str(source), ReadOnly=True, Untitled=False, WithWindow=False)
    try:
        pres.SaveAs(str(pdf), 32)  # ppSaveAsPDF
    finally:
        pres.Close()


# -------------------------------------------------------------- elsewhere


def _export_soffice(source, pdf):
    exe = shutil.which("soffice") or shutil.which("libreoffice")
    if not exe:
        raise OfficeError(
            "no Office renderer found",
            remedy="install Microsoft Office (macOS/Windows) or LibreOffice (soffice on PATH)",
        )
    subprocess.run(
        [exe, "--headless", "--convert-to", "pdf", "--outdir", str(pdf.parent), str(source)],
        check=True,
        capture_output=True,
        timeout=SAVE_TIMEOUT,
    )
    produced = pdf.parent / (source.stem + ".pdf")
    if produced != pdf:
        os.replace(produced, pdf)
