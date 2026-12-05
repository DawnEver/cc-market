"""docx → PDF via Word COM (a private, invisible Word process).

ON DEMAND ONLY — not part of the daily edit loop. Use when a PDF is
actually needed (uploads, final review). Fails if the file is open in Word.

Usage:  academia-docx pdf <input.docx> [output.pdf]
"""

import os

from academia.documents.docx.word import close_quietly, open_read_only, private_word


def convert(docx_path, pdf_path):
    with private_word() as word:
        doc = open_read_only(word, os.path.abspath(docx_path))
        try:
            doc.SaveAs(os.path.abspath(pdf_path), FileFormat=17)  # wdFormatPDF
        finally:
            close_quietly(doc)
    return pdf_path
