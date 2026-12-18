"""Bounded parsers; ambiguous formats produce actionable errors."""

import csv
import io
import zipfile
from pathlib import Path


def extract(path: Path):
    ext = path.suffix.lower()
    blocks = []

    def add(text, locator):
        text = text.strip()
        for i in range(0, len(text), 1800):
            blocks.append({"locator": locator, "text": text[i : i + 1800]})
        if len(blocks) > 500:
            raise ValueError("Too much text. Split the document into smaller files.")

    if ext in {".docx", ".xlsx"}:
        with zipfile.ZipFile(path) as archive:
            if sum(x.file_size for x in archive.infolist()) > 50 * 1024 * 1024:
                raise ValueError("Expanded file exceeds the 50 MB processing limit.")
    if ext in {".txt", ".md", ".csv"}:
        raw = path.read_bytes()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1252")
        if "\x00" in text:
            raise ValueError("This is not a supported text document.")
        if ext == ".csv":
            for n, row in enumerate(csv.reader(io.StringIO(text)), 1):
                add(" | ".join(row), f"row {n}")
        else:
            for n, paragraph in enumerate(text.split("\n\n"), 1):
                add(paragraph, f"paragraph {n}")
    elif ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(path)
        if reader.is_encrypted:
            raise ValueError(
                "Password-protected PDF. Upload an authorized unlocked copy."
            )
        if len(reader.pages) > 30:
            raise ValueError("Upload at most 30 PDF pages at a time.")
        for n, page in enumerate(reader.pages):
            text = page.extract_text() or ""
            if len(text.strip()) < 30:
                import pypdfium2

                with pypdfium2.PdfDocument(str(path)) as pdf:
                    text = ocr(pdf[n].render(scale=1.5).to_pil())
            add(text, f"page {n + 1}")
    elif ext in {".png", ".jpg", ".jpeg", ".webp"}:
        from PIL import Image

        with Image.open(path) as picture:
            if picture.width * picture.height > 20_000_000:
                raise ValueError("Image exceeds the 20 megapixel limit.")
            add(ocr(picture), "image 1 (OCR; verify against original)")
    elif ext == ".docx":
        from docx import Document

        doc = Document(path)
        if "<w:ins " in doc.element.xml or "<w:del " in doc.element.xml:
            raise ValueError(
                "Tracked changes detected. Upload a reviewed copy with changes resolved."
            )
        for n, paragraph in enumerate(doc.paragraphs, 1):
            add(paragraph.text, f"paragraph {n}")
        for n, table in enumerate(doc.tables, 1):
            add(
                "\n".join(" | ".join(c.text for c in row.cells) for row in table.rows),
                f"table {n}",
            )
    elif ext == ".xlsx":
        from openpyxl import load_workbook

        book = load_workbook(path, read_only=True, data_only=False)
        try:
            for sheet in book:
                if sheet.max_row > 5000 or sheet.max_column > 100:
                    raise ValueError(
                        "Workbook exceeds 5,000 rows or 100 columns per sheet."
                    )
                for n, row in enumerate(sheet.iter_rows(values_only=True), 1):
                    if any(isinstance(c, str) and c.startswith("=") for c in row):
                        raise ValueError(
                            "Workbook contains formulas. Export calculated values to CSV first."
                        )
                    add(
                        " | ".join("" if v is None else str(v) for v in row),
                        f"{sheet.title}, row {n}",
                    )
        finally:
            book.close()
    if not blocks:
        raise ValueError(
            "No readable text found. Try a clearer scan or a text-based file."
        )
    return blocks


def ocr(picture):
    import pytesseract

    from .config import tesseract_path

    executable = tesseract_path()
    if not executable:
        raise ValueError(
            "OCR requires Tesseract. It is included in Docker; install it locally to enable image extraction."
        )
    pytesseract.pytesseract.tesseract_cmd = executable
    return pytesseract.image_to_string(picture.convert("RGB"), timeout=15)
