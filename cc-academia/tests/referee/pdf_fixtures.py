"""Tiny in-memory PDFs for the contact tests."""

from __future__ import annotations

import pytest

from conftest import extra


def one_page_pdf(text: str) -> bytes:
    """A real PDF, so the reader is exercised rather than a stub of it."""
    fitz = pytest.importorskip(**extra("pdf", module="fitz"))
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), text)
    return document.tobytes()


def three_page_pdf(*texts: str) -> bytes:
    fitz = pytest.importorskip(**extra("pdf", module="fitz"))
    document = fitz.open()
    for text in texts:
        page = document.new_page()
        page.insert_text((72, 72), text)
    return document.tobytes()
