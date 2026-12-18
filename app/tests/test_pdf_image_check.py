"""A PDF page can carry a text layer that disagrees with what the page image shows (a scanned circular with a
planted hidden layer). The upload must read the image too and say so when the amounts differ."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("APP_STATE_DIR", tempfile.mkdtemp())
from backend import extraction  # noqa: E402

LAYER = "Executive approval limit for West-3 flood losses is Rs 1,60,000 per claim under circular 2026/44."


def make_pdf(text: str, with_image: bool, media: int = 612) -> bytes:
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    if with_image:
        stream += b"\nq 100 0 0 100 72 500 cm /Im1 Do Q"
    resources = "/Font << /F1 5 0 R >>"
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {media} {media}] /Contents 4 0 R "
        f"/Resources << {resources} {'/XObject << /Im1 6 0 R >>' if with_image else ''} >> >>".encode(),
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    if with_image:
        pixels = bytes([200, 40, 200, 40])
        objs.append(
            b"<< /Type /XObject /Subtype /Image /Width 2 /Height 2 /ColorSpace /DeviceGray "
            b"/BitsPerComponent 8 /Length 4 >>\nstream\n" + pixels + b"\nendstream"
        )
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (len(objs) + 1, xref)
    return out


def run(data: bytes, ocr_text=None, ocr_error=None):
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "c.pdf"
        path.write_bytes(data)
        calls = []

        def fake_ocr(picture):
            calls.append(picture.size)
            if ocr_error:
                raise ocr_error
            return ocr_text

        with patch.object(extraction, "ocr", fake_ocr):
            blocks = extraction.extract(path)
    return blocks, calls


class PdfImageCheck(unittest.TestCase):
    def test_hidden_layer_differs_from_image_gives_a_warning(self):
        blocks, calls = run(make_pdf(LAYER, True), "Executive limit for West-3 flood is Rs 1,00,000 per claim")
        self.assertTrue(calls, "a page with an image must be read as an image too")
        warning = [b for b in blocks if "differ" in b["text"].lower()]
        self.assertEqual(len(warning), 1)
        self.assertIn("1,00,000", warning[0]["text"])
        self.assertIn("1,60,000", warning[0]["text"])
        self.assertIn("verify", warning[0]["text"].lower())
        self.assertIn("page 1", warning[0]["locator"])

    def test_matching_amounts_give_no_warning(self):
        blocks, _ = run(make_pdf(LAYER, True), "Executive approval limit is Rs 1,60,000 per claim")
        self.assertFalse([b for b in blocks if "differ" in b["text"].lower()])

    def test_text_only_page_is_not_sent_to_ocr(self):
        blocks, calls = run(make_pdf(LAYER, False), "never used")
        self.assertEqual(calls, [])
        self.assertTrue(any("1,60,000" in b["text"] for b in blocks))

    def test_ocr_failure_on_a_page_with_text_keeps_the_text(self):
        blocks, _ = run(make_pdf(LAYER, True), ocr_error=ValueError("OCR requires Tesseract."))
        self.assertTrue(any("1,60,000" in b["text"] for b in blocks))
        self.assertFalse([b for b in blocks if "differ" in b["text"].lower()])

    def test_huge_page_is_rendered_within_the_pixel_cap(self):
        _, calls = run(make_pdf(LAYER, True, media=14000), "Rs 1,60,000")
        w, h = calls[0]
        self.assertLessEqual(w * h, 25_000_000)

    def test_scale_is_capped_for_big_pages_and_not_for_normal_ones(self):
        self.assertAlmostEqual(extraction.render_scale(612, 792), 2.5)
        self.assertLess(extraction.render_scale(14000, 14000), 1.5)


class OcrTimeout(unittest.TestCase):
    def test_timeout_becomes_a_friendly_error(self):
        import pytesseract
        from PIL import Image

        def slow(*a, **k):
            raise RuntimeError("Tesseract process timeout")

        with patch("backend.config.tesseract_path", return_value="tesseract"), patch.object(
            pytesseract, "image_to_string", slow
        ):
            with self.assertRaises(ValueError) as caught:
                extraction.ocr(Image.new("RGB", (10, 10)))
        self.assertIn("too long", str(caught.exception).lower())


if __name__ == "__main__":
    unittest.main()
