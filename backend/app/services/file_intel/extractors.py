"""Text extraction for each supported kind.

These functions run INSIDE the isolated worker process (worker.py). They take a
plain `limits` dict and import nothing from the app's configuration, so the
worker never loads server settings or secrets.

Output convention: extracted text is divided into sections introduced by a
marker line  ⟦label⟧  (e.g. ⟦page 3⟧, ⟦slide 2⟧, ⟦sheet Sales⟧, ⟦file src/app.py⟧).
retrieval.py uses the markers to cite page / sheet / file / line. The marker
characters are stripped from document content so a file can't forge a section.
"""
from __future__ import annotations

import csv
import io
import os
import re
import signal
import shutil
import subprocess
import tempfile
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from app.services import winproc   # stdlib-only; no app configuration

OPEN, CLOSE = "\u27e6", "\u27e7"   # ⟦ ⟧


class ExtractionError(Exception):
    """Message is safe to show to the user."""


@dataclass
class Extraction:
    text: str = ""
    page_count: int | None = None
    warnings: list[str] = field(default_factory=list)
    truncated: bool = False
    meta: dict = field(default_factory=dict)


def clean(text: str) -> str:
    text = text.replace(OPEN, "[").replace(CLOSE, "]").replace("\r\n", "\n").replace("\r", "\n")
    return "".join(ch for ch in text if ch == "\n" or ch == "\t" or ch >= " ")


def marker(label: str) -> str:
    return f"{OPEN}{clean(label).replace(chr(10), ' ')[:200]}{CLOSE}"


def cap(text: str, max_chars: int, ex: Extraction) -> str:
    if len(text) > max_chars:
        ex.truncated = True
        ex.warnings.append(f"Text was cut at {max_chars:,} characters; later content is not available to the assistant.")
        return text[:max_chars]
    return text


def check_zip_bomb(path: str, max_uncompressed_mb: int) -> None:
    try:
        with zipfile.ZipFile(path) as zf:
            total = sum(i.file_size for i in zf.infolist())
    except zipfile.BadZipFile:
        raise ExtractionError("The file is corrupted or not a valid Office document.") from None
    if total > max_uncompressed_mb * 1024 * 1024:
        raise ExtractionError(f"The document expands to more than {max_uncompressed_mb} MB when unpacked, so it was rejected as unsafe.")


def decode_bytes(raw: bytes, ex: Extraction) -> str:
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", errors="replace")
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        ex.warnings.append("The file is not valid UTF-8; it was read as Latin-1, so some characters may look wrong.")
        return raw.decode("latin-1")


def extract_text_file(path: str, limits: dict, kind: str = "text") -> Extraction:
    ex = Extraction()
    max_chars = limits["max_chars"]
    with open(path, "rb") as fh:
        raw = fh.read(max_chars * 4 + 1)
    text = clean(decode_bytes(raw, ex))
    text = cap(text, max_chars, ex)
    ex.text = text
    ex.meta = {"lines": text.count("\n") + (1 if text and not text.endswith("\n") else 0)}
    if not text.strip():
        raise ExtractionError("The file is empty.")
    return ex


def extract_csv(path: str, limits: dict) -> Extraction:
    ex = extract_text_file(path, limits, "csv")
    sample = ex.text[:8192]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    try:
        header = next(csv.reader(io.StringIO(ex.text), dialect))
    except (StopIteration, csv.Error):
        header = []
    rows = max(0, ex.meta["lines"] - 1)
    ex.meta.update({"columns": [clean(h)[:80] for h in header[:100]], "rows": rows, "delimiter": dialect.delimiter})
    return ex


class OcrError(Exception):
    """Why one OCR call produced nothing. `code` is safe to show to a user; it never carries paths or server details."""
    code = "failed"


class OcrUnavailable(OcrError):
    """OCR cannot run at all on this server (binary missing/unusable, language data missing): stop trying for this file."""
    code = "unavailable"


class OcrLanguageMissing(OcrUnavailable):
    code = "language_missing"


class OcrTimeout(OcrError):
    code = "timeout"


_OCR_LANG_RE = re.compile(r"[A-Za-z0-9_]{2,24}(\+[A-Za-z0-9_]{2,24}){0,4}")
_OCR_MAX_RECORDED_ERRORS = 50


def _ocr_settings(limits: dict) -> dict:
    """Every OCR bound in one place. Missing keys fall back to safe defaults so older callers keep working."""
    lang = str(limits.get("ocr_languages") or "eng")
    if not _OCR_LANG_RE.fullmatch(lang):          # becomes Tesseract's -l argument; never trust it blindly
        lang = "eng"
    cpu = float(limits.get("cpu_seconds", 30) or 30)
    budget = float(limits.get("ocr_time_budget_seconds") or 0) or max(5.0, 0.6 * cpu)
    return {
        "lang": lang,
        "tesseract_cmd": limits.get("tesseract_cmd") or None,
        "max_pages": max(1, int(limits.get("ocr_max_pages", 50))),
        "max_pixels": max(1_000_000, int(limits.get("ocr_max_pixels", 25_000_000))),
        "page_timeout": max(1.0, float(limits.get("ocr_page_timeout_seconds", 20))),
        "budget": budget,
        "table_budget": max(5.0, 0.85 * cpu),
    }


def _note(errors: list, page: int, code: str) -> None:
    if len(errors) < _OCR_MAX_RECORDED_ERRORS:
        errors.append({"page": page, "error": code})


def _page_list(pages: list[int], limit: int = 15) -> str:
    return ", ".join(map(str, pages[:limit])) + ("\u2026" if len(pages) > limit else "")


_probed: set[str] = set()


def _probe_tesseract(cmd: str, timeout: float) -> None:
    """Run `tesseract --version` ONCE per worker, with a timeout.

    pytesseract does the same call on first use WITHOUT any timeout, so a wedged binary (for example one held up by an
    antivirus scan on first launch) would stall the worker until the parent's hard kill and the per-page timeout would
    never apply. Doing it first, bounded, closes that gap; the unbounded call that follows then hits a warm binary.
    """
    if cmd in _probed:
        return
    try:
        subprocess.run([cmd, "--version"], stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout, check=False,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        raise OcrTimeout() from None
    except OSError:
        raise OcrUnavailable() from None
    _probed.add(cmd)


def _call_timeout(ocr: dict, deadline: float) -> float:
    """Per-call limit: the page limit, but never beyond what is left of the file's OCR budget (and always > 0)."""
    return max(1.0, min(ocr["page_timeout"], deadline - time.monotonic()))


def _prepare_ocr_image(image, max_pixels: int):
    """Orient by EXIF (Tesseract ignores it, so phone photos would come out sideways), normalise the colour mode and
    bound the pixel count. Returns (image, scale); scale < 1 means the image was shrunk."""
    from PIL import Image, ImageOps
    try:
        orientation = image.getexif().get(0x0112, 1)
    except Exception:  # noqa: BLE001 - unreadable EXIF must not block OCR
        orientation = 1
    if orientation not in (0, 1, None):
        image = ImageOps.exif_transpose(image)
    if image.mode not in ("RGB", "L"):
        image = image.convert("RGB")
    scale = 1.0
    pixels = image.width * image.height
    if pixels > max_pixels:
        scale = (max_pixels / pixels) ** 0.5
        image = image.resize((max(1, int(image.width * scale)), max(1, int(image.height * scale))), Image.Resampling.LANCZOS)
    return image, scale


def _render_pdf_page(doc, index: int, max_pixels: int, base_scale: float = 1.5):
    """Rasterize one PDF page for OCR with a hard cap on the pixel count.

    A PDF can declare an enormous page (a few hundred bytes of file can ask for gigabytes of pixels), so the scale is
    reduced until width x height fits `max_pixels`. Returns (PIL image, scale) or (None, 0.0) for a degenerate page.
    """
    import fitz
    from PIL import Image
    page = doc.load_page(index)
    area = float(page.rect.width) * float(page.rect.height)
    if not area > 0:
        return None, 0.0
    scale = base_scale
    if area * scale * scale > max_pixels:
        scale = (max_pixels / area) ** 0.5
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csRGB, alpha=False)
    image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    return image, scale


def _ocr_image(image, lang: str = "eng", timeout: float = 0, tesseract_cmd: str | None = None) -> tuple[str, float | None]:
    """OCR one raster page (Tesseract is optional and never invoked through a shell).

    Returns (text, mean word confidence 0..1) with the page's line and paragraph breaks kept. Raises OcrUnavailable /
    OcrLanguageMissing (OCR cannot run), OcrTimeout, or OcrError (this page failed) so callers can tell "no text on the
    page" apart from "OCR did not work" instead of silently treating both as an empty page.
    """
    try:
        import pytesseract
        from pytesseract import Output
    except ImportError:
        raise OcrUnavailable() from None
    if tesseract_cmd:
        pytesseract.pytesseract.tesseract_cmd = str(tesseract_cmd)
    _probe_tesseract(str(pytesseract.pytesseract.tesseract_cmd), min(float(timeout) or 15.0, 15.0))
    try:
        data = pytesseract.image_to_data(image, lang=lang, output_type=Output.DICT, config="--psm 3", timeout=timeout)
    except MemoryError:
        raise
    except pytesseract.TesseractNotFoundError:
        raise OcrUnavailable() from None
    except pytesseract.TesseractError as exc:
        detail = str(exc).lower()
        if any(m in detail for m in ("failed loading language", "couldn't load any languages", "could not initialize tesseract",
                                     "error opening data file")):
            raise OcrLanguageMissing() from None
        raise OcrError() from None
    except RuntimeError as exc:                      # pytesseract: "Tesseract process timeout"
        if "timeout" in str(exc).lower():
            raise OcrTimeout() from None
        raise OcrError() from None
    except OSError:                                   # e.g. permission denied / not a valid executable
        raise OcrUnavailable() from None
    except SystemExit:                                # pytesseract exits (!) when `tesseract --version` is unparseable or too old
        raise OcrUnavailable() from None
    except Exception:  # noqa: BLE001 - one bad page is a page warning, not a worker crash
        raise OcrError() from None

    texts = data.get("text", [])
    blocks, pars, lines, confs = (data.get(k) or [0] * len(texts) for k in ("block_num", "par_num", "line_num", "conf"))
    rows: list[list] = []        # [(block, paragraph), [words of one line]]
    confidences: list[float] = []
    last_key = None
    for i, raw in enumerate(texts):
        word = clean(str(raw)).strip()
        try:
            score = float(confs[i])
        except (TypeError, ValueError, IndexError):
            score = -1
        if not word or score < 0:
            continue
        key = (blocks[i], pars[i], lines[i])
        if key != last_key:
            rows.append([(blocks[i], pars[i]), []])
            last_key = key
        rows[-1][1].append(word)
        confidences.append(score)
    out: list[str] = []
    previous = None
    for group, words in rows:
        if previous is not None and group != previous:
            out.append("")                            # blank line between paragraphs / blocks
        out.append(" ".join(words))
        previous = group
    average = round(sum(confidences) / len(confidences) / 100, 3) if confidences else None
    return "\n".join(out), average


def _extract_pdf_tables(path: str, max_pages: int, only_pages: list[int] | None = None, deadline: float | None = None) -> list[dict]:
    """Conservative digitally-generated PDF table extraction with page provenance.

    `only_pages` restricts the work to pages that have a real text layer (a scanned page has no digital table), and
    `deadline` (time.monotonic) stops early so slow table detection can never cost the text that was already extracted.
    """
    try:
        import pdfplumber
    except ImportError:
        return []
    wanted = set(only_pages) if only_pages is not None else None
    tables = []
    try:
        with pdfplumber.open(path) as pdf:
            for page_no, page in enumerate(pdf.pages[:max_pages], start=1):
                if wanted is not None and page_no not in wanted:
                    continue
                if deadline is not None and time.monotonic() >= deadline:
                    break
                for table_no, rows in enumerate(page.extract_tables() or [], start=1):
                    normalized = [[clean(str(cell or "")).strip() for cell in row] for row in rows]
                    if any(any(cell for cell in row) for row in normalized):
                        tables.append({"page": page_no, "table": table_no, "rows": normalized,
                                       "quality": "extracted; cell boundaries may be uncertain"})
    except Exception:  # noqa: BLE001
        return tables
    return tables


def _ocr_unavailable_message(code: str, consequence: str = "scanned pages were not read") -> str:
    if code == "language_missing":
        return f"OCR language data is not installed on this server, so {consequence}."
    if code == "pymupdf_missing":
        return "PyMuPDF is not installed on this server, so scanned pages could not be prepared for OCR."
    return f"OCR is unavailable on this server (the Tesseract program could not be run), so {consequence}."


def extract_pdf(path: str, limits: dict) -> Extraction:
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError
    ex = Extraction()
    try:
        reader = PdfReader(path, strict=False)
        if reader.is_encrypted:
            try:
                ok = reader.decrypt("")
            except Exception:  # noqa: BLE001
                ok = 0
            if not ok:
                raise ExtractionError("This PDF is password-protected, so its text can't be read.")
        total = len(reader.pages)
    except ExtractionError:
        raise
    except (PyPdfError, OSError, ValueError, KeyError, AttributeError, TypeError, RecursionError):
        raise ExtractionError("This PDF could not be read; it may be corrupted.") from None
    ex.page_count = total
    ex.meta["pages_processed"] = min(total, limits["pdf_max_pages"])
    max_pages = limits["pdf_max_pages"]
    if total > max_pages:
        ex.truncated = True
        ex.warnings.append(f"The PDF has {total} pages; only the first {max_pages} were read.")

    ocr = _ocr_settings(limits)
    started = time.monotonic()
    deadline = started + ocr["budget"]
    parts, empty_pages, chars = [], [], 0
    text_pages, ocr_pages, ocr_confidence = [], [], []
    skipped_limit, skipped_budget, shrunk_pages, ocr_errors = [], [], [], []
    attempted, ocr_off, doc = 0, None, None
    try:
        for i in range(min(total, max_pages)):
            try:
                page_text = clean(reader.pages[i].extract_text() or "").strip()
            except Exception:  # noqa: BLE001 - one bad page must not sink the document
                page_text = ""
                ex.warnings.append(f"Page {i + 1} could not be read.")
            if page_text:
                text_pages.append(i + 1)
            elif ocr_off is None:
                # Rasterize only pages lacking embedded text. Page count, pixel count, per-call time and total time are all bounded;
                # pages we decline to OCR are reported below instead of vanishing.
                if attempted >= ocr["max_pages"]:
                    skipped_limit.append(i + 1)
                elif time.monotonic() >= deadline:
                    skipped_budget.append(i + 1)
                else:
                    attempted += 1
                    try:
                        if doc is None:
                            import fitz
                            doc = fitz.open(path)
                        image, scale = _render_pdf_page(doc, i, ocr["max_pixels"])
                        if image is not None:
                            if scale < 1.0:
                                shrunk_pages.append(i + 1)
                            page_text, confidence = _ocr_image(image, ocr["lang"], _call_timeout(ocr, deadline), ocr["tesseract_cmd"])
                            del image
                            if page_text:
                                ocr_pages.append(i + 1)
                                if confidence is not None:
                                    ocr_confidence.append(confidence)
                    except ImportError:
                        ocr_off = "pymupdf_missing"
                    except OcrUnavailable as exc:
                        ocr_off = exc.code
                    except OcrError as exc:
                        _note(ocr_errors, i + 1, exc.code)
                    except MemoryError:
                        _note(ocr_errors, i + 1, "memory")
                    except Exception:  # noqa: BLE001 - e.g. a page whose content cannot be rendered
                        _note(ocr_errors, i + 1, "render_failed")
            if not page_text:
                if i + 1 not in skipped_limit and i + 1 not in skipped_budget:
                    empty_pages.append(i + 1)
                continue
            parts.append(f"{marker(f'page {i + 1}')}\n{page_text}")
            chars += len(page_text)
            if chars > limits["max_chars"]:
                break
    finally:
        if doc is not None:
            doc.close()

    if empty_pages:
        ex.warnings.append(f"No readable text or OCR result on page(s) {_page_list(empty_pages)}.")
    if ocr_off:
        ex.warnings.append(_ocr_unavailable_message(ocr_off))
    if skipped_limit:
        ex.truncated = True
        ex.warnings.append(f"OCR is limited to {ocr['max_pages']} pages per file; scanned page(s) {_page_list(skipped_limit)} were not read.")
    if skipped_budget:
        ex.truncated = True
        ex.warnings.append(f"OCR stopped after its {ocr['budget']:.0f}-second time budget; scanned page(s) {_page_list(skipped_budget)} were not read.")
    timed_out = [e["page"] for e in ocr_errors if e["error"] == "timeout"]
    failed = [e["page"] for e in ocr_errors if e["error"] != "timeout"]
    if timed_out:
        ex.warnings.append(f"OCR timed out on page(s) {_page_list(timed_out)}.")
    if failed:
        ex.warnings.append(f"OCR failed on page(s) {_page_list(failed)}.")
    if shrunk_pages:
        ex.warnings.append(f"Page(s) {_page_list(shrunk_pages)} are very large and were reduced before OCR; recognition may be poor.")
    if ocr_pages:
        ex.warnings.append("OCR was used on scanned pages; verify recognition, especially numbers and handwriting.")
    average = round(sum(ocr_confidence) / len(ocr_confidence), 3) if ocr_confidence else None
    ex.meta["ocr_pages"] = ocr_pages
    ex.meta["ocr_confidence_average"] = average
    ex.meta["ocr_used"] = bool(ocr_pages)                      # same keys the image path reports (the UI reads these)
    ex.meta["ocr_confidence"] = average
    ex.meta["ocr_status"] = (ocr_off or ("partial" if (skipped_limit or skipped_budget or ocr_errors) else
                                          "ok" if ocr_pages else "no_text" if attempted else "not_needed"))
    if skipped_limit or skipped_budget:
        ex.meta["ocr_pages_skipped"] = sorted(skipped_limit + skipped_budget)
    if ocr_errors:
        ex.meta["ocr_errors"] = ocr_errors
    if attempted:
        ex.meta["ocr_languages"] = ocr["lang"]

    # Digital tables only exist on pages with a text layer; bound the time so slow detection never costs the text already read.
    tables = _extract_pdf_tables(path, min(total, max_pages), only_pages=text_pages, deadline=started + ocr["table_budget"])
    if text_pages and time.monotonic() >= started + ocr["table_budget"]:
        ex.warnings.append("Table extraction stopped at the time limit; some tables may be missing.")
    ex.meta["tables"] = tables
    ex.meta["table_count"] = len(tables)
    for table in tables:
        rows = _table_rows(table["rows"])
        if rows:
            parts.append(f"{marker(f'page {table["page"]} table {table["table"]}')}\n{rows}")
    ex.text = cap("\n\n".join(parts), limits["max_chars"], ex)
    if not ex.text.strip():
        if ocr_off:
            raise ExtractionError(f"No text could be extracted. {_ocr_unavailable_message(ocr_off)} Ask an administrator to check the OCR setup.")
        if skipped_limit or skipped_budget:
            raise ExtractionError("No text could be extracted: the pages need OCR, which stopped at its page or time limit before reading any of them.")
        if ocr_errors:
            raise ExtractionError("No text could be extracted: OCR failed or timed out on the scanned pages.")
        raise ExtractionError("No text could be extracted. The pages appear to contain no readable text.")
    return ex


def _table_rows(rows) -> str:
    lines = []
    for row in rows:
        cells = [clean(str(c) if c is not None else "").replace("\n", " ").strip() for c in row]
        if any(cells):
            lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def extract_docx(path: str, limits: dict) -> Extraction:
    check_zip_bomb(path, limits["office_max_uncompressed_mb"])
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    ex = Extraction()
    try:
        doc = Document(path)
    except Exception:  # noqa: BLE001
        raise ExtractionError("This DOCX could not be read; it may be corrupted.") from None
    blocks, tables = [], 0
    for child in doc.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            para = Paragraph(child, doc)
            text = clean(para.text).strip()
            if not text:
                continue
            style = (para.style.name or "") if para.style is not None else ""
            if style.lower().startswith("heading"):
                level = "".join(ch for ch in style if ch.isdigit()) or "1"
                text = "#" * min(int(level), 6) + " " + text
            blocks.append(text)
        elif tag == "tbl":
            tables += 1
            table = Table(child, doc)
            rendered = _table_rows([[c.text for c in row.cells] for row in table.rows])
            if rendered:
                blocks.append(f"[table {tables}]\n{rendered}")
    ex.meta = {"tables": tables, "paragraphs": len(blocks)}
    ex.warnings.append("Headers, footers, comments and text boxes are not extracted.")
    ex.text = cap("\n\n".join(blocks), limits["max_chars"], ex)
    if not ex.text.strip():
        raise ExtractionError("The document contains no readable text.")
    return ex


def extract_xlsx(path: str, limits: dict) -> Extraction:
    check_zip_bomb(path, limits["office_max_uncompressed_mb"])
    from openpyxl import load_workbook
    ex = Extraction()
    # Uploads are stored under random, extension-less names, and openpyxl rejects PATHS whose
    # extension it doesn't recognise, so pass a file object (no extension check applies).
    fh = open(path, "rb")
    try:
        wb = load_workbook(fh, read_only=True, data_only=True)
    except Exception:  # noqa: BLE001
        fh.close()
        raise ExtractionError("This XLSX could not be read; it may be corrupted or password-protected.") from None
    try:
        sheets = wb.worksheets
        if len(sheets) > limits["sheet_max_sheets"]:
            ex.truncated = True
            ex.warnings.append(f"The workbook has {len(sheets)} sheets; only the first {limits['sheet_max_sheets']} were read.")
        parts, info = [], []
        for ws in sheets[: limits["sheet_max_sheets"]]:
            rows_out, n = [], 0
            for n, row in enumerate(ws.iter_rows(values_only=True, max_row=limits["sheet_max_rows"] + 1,
                                                 max_col=limits["sheet_max_cols"]), start=1):
                if n > limits["sheet_max_rows"]:
                    ex.truncated = True
                    ex.warnings.append(f"Sheet '{clean(ws.title)}' was cut at {limits['sheet_max_rows']} rows.")
                    break
                cells = [clean(str(c)).replace("\n", " ").strip() if c is not None else "" for c in row]
                while cells and not cells[-1]:      # don't pad every row out to max_col with empty cells
                    cells.pop()
                if cells:
                    rows_out.append(f"r{n}: " + " | ".join(cells))
            info.append({"name": clean(ws.title)[:80], "rows_read": min(n, limits["sheet_max_rows"])})
            if rows_out:
                parts.append(f"{marker('sheet ' + ws.title)}\n" + "\n".join(rows_out))
    finally:
        wb.close()
        fh.close()
    ex.meta = {"sheets": info}
    ex.warnings.append("Formula cells show their last saved value; formulas are not recalculated.")
    ex.text = cap("\n\n".join(parts), limits["max_chars"], ex)
    if not ex.text.strip():
        raise ExtractionError("The workbook contains no data.")
    return ex


def _shape_text(shape, out: list[str]) -> None:
    if getattr(shape, "shape_type", None) == 6 and hasattr(shape, "shapes"):   # group
        for s in shape.shapes:
            _shape_text(s, out)
        return
    if getattr(shape, "has_text_frame", False) and shape.has_text_frame:
        text = clean(shape.text_frame.text).strip()
        if text:
            out.append(text)
    if getattr(shape, "has_table", False) and shape.has_table:
        rendered = _table_rows([[c.text for c in row.cells] for row in shape.table.rows])
        if rendered:
            out.append(rendered)


def extract_pptx(path: str, limits: dict) -> Extraction:
    check_zip_bomb(path, limits["office_max_uncompressed_mb"])
    from pptx import Presentation
    ex = Extraction()
    try:
        prs = Presentation(path)
    except Exception:  # noqa: BLE001
        raise ExtractionError("This PPTX could not be read; it may be corrupted.") from None
    parts = []
    slides = list(prs.slides)
    ex.page_count = len(slides)
    for i, slide in enumerate(slides, start=1):
        out: list[str] = []
        for shape in slide.shapes:
            _shape_text(shape, out)
        notes = ""
        if getattr(slide, "has_notes_slide", False) and slide.has_notes_slide:
            notes = clean(slide.notes_slide.notes_text_frame.text).strip() if slide.notes_slide.notes_text_frame else ""
        body = "\n".join(out) + (f"\n[speaker notes]\n{notes}" if notes else "")
        if body.strip():
            parts.append(f"{marker(f'slide {i}')}\n{body}")
    ex.text = cap("\n\n".join(parts), limits["max_chars"], ex)
    if not ex.text.strip():
        raise ExtractionError("The presentation contains no readable text.")
    return ex


def inspect_image(path: str, limits: dict) -> Extraction:
    from PIL import Image, ImageSequence
    Image.MAX_IMAGE_PIXELS = limits["image_max_pixels"]
    ex = Extraction()
    try:
        with Image.open(path) as img:
            width, height, fmt = img.width, img.height, img.format
            frames = int(getattr(img, "n_frames", 1) or 1)
            if width * height > limits["image_max_pixels"]:
                raise ExtractionError(f"The image is too large ({width}×{height}).")
            img.verify()
        with Image.open(path) as metadata_image:
            exif_present = bool(metadata_image.getexif())
    except ExtractionError:
        raise
    except Exception:  # noqa: BLE001 (incl. DecompressionBombError)
        raise ExtractionError("This image could not be read or is too large.") from None
    ex.meta = {"width": width, "height": height, "format": fmt, "exif_present": exif_present, "frames": frames}

    ocr = _ocr_settings(limits)
    deadline = time.monotonic() + ocr["budget"]
    pieces, ocr_pages, confidences, ocr_errors = [], [], [], []
    skipped, read_frames, shrunk, ocr_off = 0, 0, False, None
    try:
        with Image.open(path) as img:
            # A multi-page TIFF (the usual scanner format) or animated GIF/WebP has several frames; read each, within the same bounds as PDFs.
            for index, frame in enumerate(ImageSequence.Iterator(img), start=1):
                if index > ocr["max_pages"]:
                    skipped = frames - ocr["max_pages"]
                    break
                if time.monotonic() >= deadline:
                    skipped = frames - index + 1
                    break
                read_frames = index
                if frame.width * frame.height > limits["image_max_pixels"]:
                    _note(ocr_errors, index, "too_large")
                    continue
                try:
                    prepared, scale = _prepare_ocr_image(frame, ocr["max_pixels"])
                    shrunk = shrunk or scale < 1.0
                    text, confidence = _ocr_image(prepared, ocr["lang"], _call_timeout(ocr, deadline), ocr["tesseract_cmd"])
                except OcrUnavailable as exc:
                    ocr_off = exc.code
                    break
                except OcrError as exc:
                    _note(ocr_errors, index, exc.code)
                    continue
                except MemoryError:
                    _note(ocr_errors, index, "memory")
                    continue
                if text:
                    label = "image OCR" if frames == 1 else f"page {index}"
                    pieces.append(f"{marker(label)}\n{text}")
                    ocr_pages.append(index)
                    if confidence is not None:
                        confidences.append(confidence)
    except Exception:  # noqa: BLE001
        ex.warnings.append("Image OCR could not be completed; image metadata was inspected only.")

    average = round(sum(confidences) / len(confidences), 3) if confidences else None
    ex.meta["ocr_used"] = bool(pieces)
    ex.meta["ocr_status"] = ocr_off or ("partial" if (skipped or ocr_errors) else "ok" if pieces else "no_text")
    if pieces:
        ex.text = "\n\n".join(pieces)
        ex.meta["ocr_confidence"] = average
        ex.meta["ocr_languages"] = ocr["lang"]
        if frames > 1:
            ex.meta["ocr_pages"] = ocr_pages
        ex.warnings.append("OCR text is machine-recognized; verify names, numbers and handwritten content.")
    if ocr_off:
        ex.warnings.append(_ocr_unavailable_message(ocr_off, "only image metadata was inspected"))
    elif not pieces and not ocr_errors and not skipped:
        ex.warnings.append("No OCR text was recognized; the image may contain no readable text.")
    if skipped:
        ex.truncated = True
        ex.warnings.append(f"Only the first {read_frames} of {frames} frames were OCR'd (page or time limit); the rest were not read.")
    timed_out = [e["page"] for e in ocr_errors if e["error"] == "timeout"]
    failed = [e["page"] for e in ocr_errors if e["error"] != "timeout"]
    if timed_out:
        ex.warnings.append(f"OCR timed out on frame(s) {_page_list(timed_out)}.")
    if failed:
        ex.warnings.append(f"OCR failed on frame(s) {_page_list(failed)}.")
    if ocr_errors:
        ex.meta["ocr_errors"] = ocr_errors
    if shrunk:
        ex.warnings.append("The image is very large and was reduced before OCR; recognition may be poor.")
    ex.warnings.append("EXIF metadata is not included in extracted text. This does not visually redact faces, IDs, handwriting or other sensitive pixels.")
    return ex


def extract_legacy_office(path: str, limits: dict, kind: str) -> Extraction:
    """Convert legacy OLE Office documents with headless LibreOffice in the isolated worker."""
    targets = {"legacy_doc": ("doc", "docx", extract_docx),
               "legacy_xls": ("xls", "xlsx", extract_xlsx),
               "legacy_ppt": ("ppt", "pptx", extract_pptx)}
    if kind not in targets:
        raise ExtractionError("Unsupported legacy Office format.")
    source_ext, target_ext, extractor = targets[kind]
    with tempfile.TemporaryDirectory(prefix="lg-office-convert-") as temp:
        source = os.path.join(temp, "input." + source_ext)
        outdir = os.path.join(temp, "out")
        os.mkdir(outdir)
        with open(path, "rb") as src, open(source, "wb") as dst:
            dst.write(src.read(limits["office_max_uncompressed_mb"] * 1024 * 1024 + 1))
        if os.path.getsize(source) > limits["office_max_uncompressed_mb"] * 1024 * 1024:
            raise ExtractionError("The legacy Office document exceeds the conversion size limit.")
        profile = Path(os.path.join(temp, "lo-profile")).resolve().as_uri()
        try:
            office_binary = shutil.which("libreoffice") or shutil.which("soffice")
            if not office_binary:
                raise FileNotFoundError("LibreOffice executable not found")
            flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
            process = subprocess.Popen([office_binary, "--headless", "--nologo", "--nodefault", "--nolockcheck", "--norestore",
                                        f"-env:UserInstallation={profile}", "--convert-to", target_ext, "--outdir", outdir, source],
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                       env=winproc.minimal_env({"PATH": os.environ.get("PATH", ""), "HOME": temp, "LANG": "C.UTF-8"},
                                                               temp_dir=temp),
                                       start_new_session=(os.name != "nt"), creationflags=flags)
            try:
                _stdout, _stderr = process.communicate(timeout=30)
            except subprocess.TimeoutExpired:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True, timeout=10)
                else:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                process.communicate()
                raise ExtractionError("Legacy Office conversion exceeded its 30-second limit.") from None
        except FileNotFoundError:
            raise ExtractionError("Legacy Office conversion is unavailable: install LibreOffice on the server.") from None
        converted = os.path.join(outdir, "input." + target_ext)
        if process.returncode != 0 or not os.path.isfile(converted):
            raise ExtractionError("The legacy Office file could not be converted; it may be damaged or password-protected.")
        ex = extractor(converted, limits)
        ex.meta["legacy_conversion"] = "LibreOffice headless; macros are not run"
        ex.warnings.append("Legacy Office content was converted in a temporary worker directory; the original upload was preserved.")
        return ex
