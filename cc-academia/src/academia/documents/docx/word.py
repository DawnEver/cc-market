"""A private Word process for COM automation (Windows, pywin32).

`DispatchEx` starts a new Word.Application instead of attaching to the one the user has open, so
quitting it at the end never closes the user's documents.
"""

import contextlib


@contextlib.contextmanager
def private_word():
    """Yield an invisible Word.Application in its own process; quit it on exit."""
    import win32com.client  # pywin32

    word = win32com.client.DispatchEx("Word.Application")
    word.Visible = False
    word.DisplayAlerts = 0  # wdAlertsNone
    try:
        yield word
    finally:
        word.Quit()


def open_read_only(word, path):
    """Open `path` read-only; a failure names the file."""
    try:
        return word.Documents.Open(path, ReadOnly=True)
    except Exception as error:
        raise OSError(f"Word cannot open {path}: {error}") from error


def close_quietly(doc):
    """Close without saving; a document Word already dropped is no error."""
    with contextlib.suppress(Exception):
        doc.Close(False)
