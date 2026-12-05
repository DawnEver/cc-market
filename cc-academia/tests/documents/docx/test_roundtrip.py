import base64
import re
import tempfile
import unittest
import zipfile
from pathlib import Path

import pytest

from academia.core.errors import UsageError
from conftest import extra

pytest.importorskip(**extra("docx"))

from docx import Document
from docx.oxml.ns import qn

from academia.documents.docx import extract, render
from academia.documents.docx import transcript as docx_transcript
from academia.documents.docx.revisions import Revision

REV = Revision.now("Test Author")


class RoundTripSafetyTests(unittest.TestCase):
    def test_document_round_trips_except_transcript_filename(self):
        with tempfile.TemporaryDirectory() as directory:
            template = Path(directory) / "template.docx"
            first_md = Path(directory) / "first.md"
            output = Path(directory) / "output.docx"
            second_md = Path(directory) / "second.md"
            doc = Document()
            paragraph = doc.add_paragraph("Plain ")
            bold = paragraph.add_run("bold")
            bold.bold = True
            table = doc.add_table(rows=2, cols=2)
            table.cell(0, 0).text = "A"
            table.cell(0, 1).text = "B"
            table.cell(1, 0).text = "1"
            table.cell(1, 1).text = "2"
            doc.save(template)

            first_md.write_text(extract.anchor_and_transcribe(str(template)), encoding="utf-8")
            render.render(str(first_md), str(template), str(output), REV)
            second_md.write_text(extract.anchor_and_transcribe(str(output)), encoding="utf-8")

            first_lines = first_md.read_text(encoding="utf-8").splitlines()[1:]
            second_lines = second_md.read_text(encoding="utf-8").splitlines()[1:]
            self.assertEqual(first_lines, second_lines)

    def test_render_uses_review_mode_by_default(self):
        with tempfile.TemporaryDirectory() as directory:
            template = Path(directory) / "template.docx"
            transcript = Path(directory) / "template.md"
            output = Path(directory) / "output.docx"
            doc = Document()
            doc.add_paragraph("Original")
            doc.save(template)
            extract.anchor_and_transcribe(str(template))
            transcript.write_text("<!-- ccx1 --> Changed\n", encoding="utf-8")

            render.render(str(transcript), str(template), str(output), REV)

            with zipfile.ZipFile(output) as package:
                document_xml = package.read("word/document.xml")
                settings_xml = package.read("word/settings.xml")
            self.assertIn(b'w:author="Test Author"', document_xml)
            self.assertIn(b"<w:trackRevisions", settings_xml)

    def test_clean_render_requires_explicit_opt_out(self):
        with tempfile.TemporaryDirectory() as directory:
            template = Path(directory) / "template.docx"
            transcript = Path(directory) / "template.md"
            output = Path(directory) / "output.docx"
            doc = Document()
            doc.add_paragraph("Original")
            doc.save(template)
            extract.anchor_and_transcribe(str(template))
            transcript.write_text("<!-- ccx1 --> Changed\n", encoding="utf-8")

            render.render(str(transcript), str(template), str(output), None)

            with zipfile.ZipFile(output) as package:
                document_xml = package.read("word/document.xml")
            self.assertNotIn(b"<w:ins", document_xml)

    def test_table_separator_has_the_effective_column_count(self):
        doc = Document()
        table = doc.add_table(rows=1, cols=2)
        table.cell(0, 0).text = "A"
        table.cell(0, 1).text = "B"

        self.assertEqual(
            docx_transcript.table_lines(extract.table_rows(table)), ["| A | B |", "|---|---|"]
        )

    def test_render_refuses_to_overwrite_template(self):
        with tempfile.TemporaryDirectory() as directory:
            template = Path(directory) / "template.docx"
            transcript = Path(directory) / "template.md"
            doc = Document()
            doc.add_paragraph("Original")
            doc.save(template)
            extract.anchor_and_transcribe(str(template))
            transcript.write_text("<!-- ccx1 --> Changed\n", encoding="utf-8")

            with self.assertRaisesRegex(UsageError, "template"):
                render.render(str(transcript), str(template), str(template), REV)

    def test_render_rejects_unknown_anchor(self):
        with tempfile.TemporaryDirectory() as directory:
            template = Path(directory) / "template.docx"
            transcript = Path(directory) / "template.md"
            output = Path(directory) / "output.docx"
            doc = Document()
            doc.add_paragraph("Original")
            doc.save(template)
            extract.anchor_and_transcribe(str(template))
            transcript.write_text("<!-- ccx999 --> Changed\n", encoding="utf-8")

            with self.assertRaisesRegex(UsageError, "ccx999"):
                render.render(str(transcript), str(template), str(output), REV)
            self.assertFalse(output.exists())

    def test_render_rejects_anchor_kind_mismatch(self):
        with tempfile.TemporaryDirectory() as directory:
            template = Path(directory) / "template.docx"
            transcript = Path(directory) / "template.md"
            output = Path(directory) / "output.docx"
            doc = Document()
            doc.add_paragraph("Original")
            doc.save(template)
            extract.anchor_and_transcribe(str(template))
            transcript.write_text("<!-- ccx1 -->\n| A |\n|---|\n| B |\n", encoding="utf-8")

            with self.assertRaisesRegex(UsageError, "ccx1"):
                render.render(str(transcript), str(template), str(output), REV)
            self.assertFalse(output.exists())

    def test_image_line_inserts_pictures_side_by_side(self):
        with tempfile.TemporaryDirectory() as directory:
            d = Path(directory)
            template, transcript, output = d / "t.docx", d / "t.md", d / "o.docx"
            png = d / "fig.png"
            png.write_bytes(
                base64.b64decode(
                    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk"
                    "YPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
                )
            )
            doc = Document()
            doc.add_paragraph("Original")
            doc.save(template)
            extract.anchor_and_transcribe(str(template))
            transcript.write_text(
                "<!-- ccx1 --> Original\n\n![a](fig.png) ![b](fig.png)\n", encoding="utf-8"
            )

            render.render(str(transcript), str(template), str(output), REV)

            out = Document(output)
            drawings = out.element.body.findall(".//" + qn("w:drawing"))
            self.assertEqual(len(drawings), 2)
            self.assertNotIn("![", "".join(p.text for p in out.paragraphs))


if __name__ == "__main__":
    unittest.main()


class NoPhantomHeaderFooterTests(unittest.TestCase):
    """Reading headers/footers must never add a part: a section without a reference stays without one."""

    def test_extract_and_render_add_no_header_or_footer_part(self):
        def parts_and_refs(path):
            with zipfile.ZipFile(path) as package:
                names = sorted(n for n in package.namelist() if "header" in n or "footer" in n)
                body = package.read("word/document.xml").decode("utf-8")
            return names, body.count("headerReference"), body.count("footerReference")

        with tempfile.TemporaryDirectory() as directory:
            template = Path(directory) / "template.docx"
            transcript = Path(directory) / "template.md"
            output = Path(directory) / "output.docx"
            doc = Document()
            doc.add_paragraph("Original")
            doc.save(template)
            before = parts_and_refs(template)
            self.assertEqual(before, ([], 0, 0))

            transcript.write_text(extract.anchor_and_transcribe(str(template)), encoding="utf-8")
            self.assertEqual(parts_and_refs(template), before)
            transcript.write_text(
                transcript.read_text(encoding="utf-8").replace("Original", "Changed"),
                encoding="utf-8",
            )
            render.render(str(transcript), str(template), str(output), REV)
            self.assertEqual(parts_and_refs(output), before)


class FirstAndEvenPageHeaderFooterTests(unittest.TestCase):
    """First-page and even-page headers/footers are transcribed and rendered like the default ones,
    and only the parts the document already has are ever touched."""

    @staticmethod
    def _parts(path):
        with zipfile.ZipFile(path) as package:
            names = sorted(n for n in package.namelist() if "header" in n or "footer" in n)
            body = package.read("word/document.xml").decode("utf-8")
        refs = sorted(
            f"{kind}:{t}"
            for kind, t in re.findall(r"<w:(header|footer)Reference w:type=\"(\w+)\"", body)
        )
        return names, refs

    def test_first_and_even_page_parts_round_trip_without_adding_parts(self):
        with tempfile.TemporaryDirectory() as directory:
            template = Path(directory) / "template.docx"
            transcript = Path(directory) / "template.md"
            output = Path(directory) / "output.docx"
            doc = Document()
            doc.add_paragraph("Body")
            section = doc.sections[0]
            section.different_first_page_header_footer = True
            doc.settings.odd_and_even_pages_header_footer = True
            section.first_page_header.paragraphs[0].text = "Title page header"
            section.even_page_footer.paragraphs[0].text = "Even page footer"
            doc.save(template)
            before = self._parts(template)
            self.assertEqual(before[1], ["footer:even", "header:first"])

            text = extract.anchor_and_transcribe(str(template))
            self.assertRegex(text, r"> \*\*FIRST PAGE HEADER\*\* .*Title page header")
            self.assertRegex(text, r"> \*\*EVEN PAGE FOOTER\*\* .*Even page footer")
            self.assertEqual(self._parts(template), before)

            transcript.write_text(
                text.replace("Title page header", "Cover header").replace(
                    "Even page footer", "Left footer"
                ),
                encoding="utf-8",
            )
            render.render(str(transcript), str(template), str(output), REV)
            self.assertEqual(self._parts(output), before)
            out = Document(output).sections[0]
            self.assertIn("Cover header", _with_insertions(out.first_page_header.paragraphs[0]))
            self.assertIn("Left footer", _with_insertions(out.even_page_footer.paragraphs[0]))


def _with_insertions(paragraph):
    """Paragraph text including tracked insertions (python-docx's .text skips w:ins runs)."""
    return "".join(t.text or "" for t in paragraph._p.iter(qn("w:t")))
