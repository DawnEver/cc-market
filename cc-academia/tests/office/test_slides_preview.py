import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pytest

pytest.importorskip("pptx", reason="the slides extra is not installed")

from PIL import Image

from academia.documents import office_pdf
from academia.documents.slides import powerpoint, preview

from .slides_fixtures import make_image, make_template


class PreviewUnitTests(unittest.TestCase):
    def test_contact_sheet_grid(self):
        with tempfile.TemporaryDirectory() as d:
            pages = [make_image(Path(d) / f"slide-{i:02d}.png", (320, 180)) for i in range(1, 6)]
            sheet = preview.contact_sheet(pages, Path(d) / "contact.png", columns=3)
            with Image.open(sheet) as im:
                w, h = im.size
        self.assertGreater(w, 3 * 200)
        self.assertGreater(h, 2 * 100)  # 5 pages, 3 columns → 2 rows

    def test_mac_staging_dir_is_inside_powerpoint_sandbox(self):
        self.assertIn("com.microsoft.Powerpoint", str(office_pdf.APPS["powerpoint"].staging))

    def test_windows_without_ghostscript_exports_png_through_powerpoint(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            page = make_image(d / "page.png", (320, 180))
            with (
                mock.patch.object(preview, "find_ghostscript", return_value=None),
                mock.patch.object(preview.platform, "system", return_value="Windows"),
                mock.patch.object(powerpoint, "export_png", return_value=[page]) as png,
                mock.patch.object(office_pdf, "export_pdf") as pdf,
            ):
                pages, sheet = preview.preview(d / "deck.pptx", d, dpi=96)
            png.assert_called_once_with(d / "deck.pptx", d, 96)
            pdf.assert_not_called()
            self.assertEqual(pages, [page])
            self.assertTrue(sheet.exists())

    def test_ghostscript_present_keeps_the_pdf_route(self):  # planted control
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            page = make_image(d / "page.png", (320, 180))
            with (
                mock.patch.object(preview, "find_ghostscript", return_value="gs"),
                mock.patch.object(preview, "rasterize", return_value=[page]),
                mock.patch.object(powerpoint, "export_png") as png,
                mock.patch.object(office_pdf, "export_pdf", return_value=d / "deck.pdf") as pdf,
            ):
                preview.preview(d / "deck.pptx", d)
            png.assert_not_called()
            pdf.assert_called_once()

    def test_default_preview_dir(self):
        p = Path("/x/task/out/deck-260930.pptx")
        self.assertEqual(preview.default_preview_dir(p), Path("/x/task/out/preview/deck-260930"))


@unittest.skipUnless(
    os.environ.get("ACADEMIA_SLIDES_POWERPOINT") == "1",
    "set ACADEMIA_SLIDES_POWERPOINT=1 to drive real PowerPoint",
)
class PowerPointIntegrationTests(unittest.TestCase):
    def test_preview_renders_every_slide(self):
        with tempfile.TemporaryDirectory() as d:
            deck = make_template(Path(d))
            pages, sheet = preview.preview(deck, Path(d) / "preview")
            self.assertEqual(len(pages), 2)
            self.assertTrue(sheet.exists())


if __name__ == "__main__":
    unittest.main()
