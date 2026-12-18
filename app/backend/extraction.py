"""Bounded parsers; ambiguous formats produce actionable errors."""

import csv
import io
import re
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
    transcribe_audio: bool = True,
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
                        layer = pdf[n].get_textpage().get_text_range() or ""
                        _read_pdf_page(pdf[n], layer, n + 1, add)
            except pypdfium2.PdfiumError as exc:
                raise ValueError(
                    "Password-protected PDF. Upload an authorized unlocked copy."
                ) from exc
        else:
            if len(reader.pages) > 30:
                raise ValueError("Upload at most 30 PDF pages at a time.")
            import pypdfium2

            with pypdfium2.PdfDocument(str(path)) as pdf:
                for n, page in enumerate(reader.pages):
                    _read_pdf_page(pdf[n], page.extract_text() or "", n + 1, add)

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
        if duration > MAX_AUDIO_SECONDS:
            raise ValueError(
                f"Upload at most {MAX_AUDIO_SECONDS // 60} minutes of audio at a time."
            )
        meta = f"WAV audio ({duration}s, {rate} Hz, {channels} ch)"
        if transcribe_audio:
            transcript = _transcribe_wav(path)  # raises ValueError when there is no usable transcript
            add(f"{meta}\n{transcript}", "audio 1 (transcript; verify against the recording)")
        else:
            # built-in corpus: no paid speech calls unless CORPUS_TRANSCRIBE_AUDIO=1
            add(meta, "audio 1")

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


MAX_AUDIO_SECONDS = 120  # four to five speech-to-text requests at most per upload


def _transcribe_wav(path: Path) -> str:
    """Transcript through the voice layer (Sarvam, then Groq), in chunks of at most 28 s.

    A recording that cannot be transcribed is refused with a reason: a 'ready' document that holds only a
    placeholder looks usable and answers nothing."""
    import asyncio
    import sys
    from concurrent.futures import ThreadPoolExecutor

    root = str(Path(__file__).resolve().parents[2])
    if root not in sys.path:
        sys.path.append(root)
    try:
        from voice_ai import engines
        from voice_ai.transcribe_file import transcribe_file
    except ImportError as exc:
        raise ValueError(
            "Audio transcription is not available on this server. Upload a text copy."
        ) from exc
    try:
        # a fresh thread, so this also works when the caller already runs an event loop
        with ThreadPoolExecutor(max_workers=1) as pool:
            text = pool.submit(lambda: asyncio.run(transcribe_file(path))).result()
    except engines.SttUnavailable as exc:
        raise ValueError(
            "The speech service is unavailable right now. Try again later or upload a text copy."
        ) from exc
    except Exception as exc:  # noqa: BLE001
        raise ValueError("The audio could not be transcribed. Upload a text copy.") from exc
    text = (text or "").strip()
    if not text:
        raise ValueError("No speech was found in this audio.")
    return text


MAX_RENDER_PIXELS = 25_000_000
_AMOUNT = re.compile(r"\d[\d,]*\d")


def render_scale(width: float, height: float, base: float = 2.5) -> float:
    """Render scale for OCR, lowered for very large pages so one page never needs more than the pixel cap."""
    if width * height * base * base <= MAX_RENDER_PIXELS:
        return base
    return max(0.1, (MAX_RENDER_PIXELS / (width * height)) ** 0.5)


def _amounts(text: str) -> set[str]:
    """Rupee-sized numbers (with a comma and 4+ digits, or 5+ digits), commas removed."""
    found = set()
    for token in _AMOUNT.findall(text or ""):
        digits = token.replace(",", "")
        if digits.isdigit() and (len(digits) >= 5 or ("," in token and len(digits) >= 4)):
            found.add(digits)
    return found


def _indian(digits: str) -> str:
    """12345678 -> 1,23,45,678 (the grouping the circulars use)."""
    head, tail = digits[:-3], digits[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ",".join(groups + [tail]) if groups else tail


def _page_has_image(page) -> bool:
    try:
        import pypdfium2

        return any(True for _ in page.get_objects(filter=[pypdfium2.raw.FPDF_PAGEOBJ_IMAGE]))
    except Exception:  # noqa: BLE001
        return False


def _read_pdf_page(page, layer: str, number: int, add) -> None:
    """Text layer first. Read the image as well when the page has no real text or carries a picture, and
    warn when the two disagree on amounts (a scanned circular can hide a different text layer)."""
    layer = (layer or "").strip()
    locator = f"page {number}"
    has_layer = len(layer) >= 30
    if has_layer and not _page_has_image(page):
        add(layer, locator)
        return
    width, height = page.get_size()
    try:
        scanned = ocr(page.render(scale=render_scale(width, height)).to_pil())
    except ValueError:
        if not has_layer:
            raise
        add(layer, locator)  # the text is still usable when the image could not be read
        return
    if not has_layer:
        add(scanned, locator)
        return
    add(layer, locator)
    from_image, from_layer = _amounts(scanned), _amounts(layer)
    if from_image != from_layer:
        def show(values):
            return ", ".join(_indian(v) for v in sorted(values, key=int)) or "none"

        add(
            "The text layer and the page image differ on amounts. "
            f"Only in the image: {show(from_image - from_layer)}. Only in the text layer: {show(from_layer - from_image)}. "
            "Verify against the original document before relying on either.",
            f"{locator} (text layer differs from image)",
        )


def ocr(picture):
    import pytesseract

    from .config import tesseract_path

    executable = tesseract_path()
    if not executable:
        raise ValueError(
            "OCR requires Tesseract. It is included in Docker; install it locally to enable image extraction."
        )
    pytesseract.pytesseract.tesseract_cmd = executable
    try:
        return pytesseract.image_to_string(picture.convert("RGB"), timeout=15)
    except RuntimeError as exc:  # pytesseract raises RuntimeError on timeout
        raise ValueError(
            "Reading the image took too long. Upload a smaller or clearer copy."
        ) from exc
