"""Bounded parsers; ambiguous formats produce actionable errors."""

import csv
import io
import wave
import zipfile
from pathlib import Path
from xml.etree import ElementTree


def extract(
    path: Path,
    *,
    allow_tracked_changes: bool = False,
    allow_formulas: bool = False,
    pdf_password: str | None = None,
):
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
        from pypdf.errors import PdfReadError, PdfStreamError

        try:
            reader = PdfReader(path)
        except (PdfReadError, PdfStreamError, OSError) as exc:
            raise ValueError("Unreadable or truncated PDF file.") from exc
        if reader.is_encrypted:
            if not pdf_password:
                raise ValueError(
                    "Password-protected PDF. Upload an authorized unlocked copy."
                )
            import pypdfium2

            try:
                with pypdfium2.PdfDocument(str(path), password=pdf_password) as pdf:
                    if len(pdf) > 30:
                        raise ValueError("Upload at most 30 PDF pages at a time.")
                    for n in range(len(pdf)):
                        text = pdf[n].get_textpage().get_text_range() or ""
                        if len(text.strip()) < 30:
                            text = ocr(pdf[n].render(scale=1.5).to_pil())
                        add(text, f"page {n + 1}")
            except pypdfium2.PdfiumError as exc:
                raise ValueError(
                    "Password-protected PDF. Upload an authorized unlocked copy."
                ) from exc
        else:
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
        has_tracked = "<w:ins " in doc.element.xml or "<w:del " in doc.element.xml
        if has_tracked and not allow_tracked_changes:
            raise ValueError(
                "Tracked changes detected. Upload a reviewed copy with changes resolved."
            )
        if has_tracked:
            for n, text in enumerate(_extract_docx_tracked(doc), 1):
                add(text, f"paragraph {n} (tracked changes)")
        else:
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
        values_book = (
            load_workbook(path, read_only=True, data_only=True)
            if allow_formulas
            else None
        )
        try:
            for idx, sheet in enumerate(book.worksheets):
                if sheet.max_row > 5000 or sheet.max_column > 100:
                    raise ValueError(
                        "Workbook exceeds 5,000 rows or 100 columns per sheet."
                    )
                val_sheet = (
                    values_book.worksheets[idx]
                    if values_book and idx < len(values_book.worksheets)
                    else None
                )
                state_tag = (
                    f" ({sheet.sheet_state})" if sheet.sheet_state != "visible" else ""
                )
                val_rows = (
                    list(val_sheet.iter_rows(values_only=True)) if val_sheet else []
                )
                for n, row in enumerate(sheet.iter_rows(values_only=True), 1):
                    has_formula = any(
                        isinstance(c, str) and c.startswith("=") for c in row
                    )
                    if has_formula and not allow_formulas:
                        raise ValueError(
                            "Workbook contains formulas. Export calculated values to CSV first."
                        )
                    cached_row = val_rows[n - 1] if n - 1 < len(val_rows) else ()
                    cells = []
                    for col_i, v in enumerate(row):
                        if isinstance(v, str) and v.startswith("="):
                            cached = (
                                cached_row[col_i] if col_i < len(cached_row) else None
                            )
                            cells.append(str(cached) if cached is not None else v)
                        else:
                            cells.append("" if v is None else str(v))
                    add(
                        " | ".join(cells),
                        f"{sheet.title}{state_tag}, row {n}",
                    )
        finally:
            book.close()
            if values_book:
                values_book.close()

    elif ext == ".wav":
        try:
            with wave.open(str(path), "rb") as wav:
                channels = wav.getnchannels()
                rate = wav.getframerate()
                frames = wav.getnframes()
                duration = round(frames / rate, 2) if rate else 0.0
        except (wave.Error, EOFError, OSError) as exc:
            raise ValueError("Unreadable or invalid WAV audio file.") from exc
        transcript = _transcribe_wav(path)
        meta = f"WAV audio ({duration}s, {rate} Hz, {channels} ch)"
        add(f"{meta}\n{transcript}" if transcript else meta, "audio 1")

    if not blocks:
        raise ValueError(
            "No readable text found. Try a clearer scan or a text-based file."
        )
    return blocks


def _extract_docx_tracked(doc) -> list[str]:
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    root = ElementTree.fromstring(doc.element.xml)
    paragraphs = []
    for p in root.iter(f"{ns}p"):
        parts = []
        for elem in p.iter():
            if elem.tag == f"{ns}t" and elem.text:
                parts.append(elem.text)
            elif elem.tag == f"{ns}delText" and elem.text:
                parts.append(f"[deleted: {elem.text}]")
        line = "".join(parts).strip()
        if line:
            paragraphs.append(line)
    return paragraphs


def _transcribe_wav(path: Path) -> str:
    try:
        import speech_recognition as sr  # type: ignore[import-not-found]

        rec = sr.Recognizer()
        with sr.AudioFile(str(path)) as source:
            audio = rec.record(source)
        return rec.recognize_sphinx(audio)
    except Exception:  # noqa: BLE001
        return "Audio uploaded; offline speech-to-text model is not installed."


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
