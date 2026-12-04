"""docx → PDF via Word COM (invisible Word instance).

ON DEMAND ONLY — not part of the daily edit loop. Use when a PDF is
actually needed (uploads, final review). Fails if the file is open in Word.

Usage:  academia-docx pdf <input.docx> [output.pdf]
"""

import os


def convert(docx_path, pdf_path):
    import win32com.client  # pywin32

    word = win32com.client.Dispatch("Word.Application")
    word.Visible = False
    word.DisplayAlerts = 0  # wdAlertsNone
    try:
        doc = word.Documents.Open(os.path.abspath(docx_path), ReadOnly=True)
        try:
            doc.SaveAs(os.path.abspath(pdf_path), FileFormat=17)  # wdFormatPDF
        finally:
            doc.Close(False)
    finally:
        word.Quit()
    return pdf_path
