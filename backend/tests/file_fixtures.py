"""Builders for real test documents (no binary fixtures checked in)."""
import io
import os
import zipfile

LIMITS = {
    "max_chars": 200_000, "pdf_max_pages": 50, "sheet_max_sheets": 5, "sheet_max_rows": 100, "sheet_max_cols": 20,
    "office_max_uncompressed_mb": 50, "zip_max_entries": 500, "zip_max_uncompressed_mb": 20, "zip_max_ratio": 200,
    "zip_max_file_read_kb": 64, "image_max_pixels": 4_000_000, "memory_limit_mb": 2048, "cpu_seconds": 30,
}


def _tesseract() -> str:
    from app.services.file_intel.ocr_locator import find_tesseract
    return find_tesseract(None) or ""


def limits(**over):
    """Worker limits for in-process extractor tests. Includes the resolved Tesseract path, exactly as the server passes it
    to the worker, so tests do not depend on tesseract being on PATH (it often is not on Windows)."""
    return {**LIMITS, "tesseract_cmd": _tesseract(), **over}


# ---------------------------------------------------------------------------------------------------------------------
# Scan builders. OCR tests need real, legible text, so a real TrueType font is required: the PIL bitmap fallback is far too
# small for Tesseract. Candidates cover Linux, Windows and macOS (the original tests only knew a Linux path).
# ---------------------------------------------------------------------------------------------------------------------
def font_candidates() -> list[str]:
    windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot") or r"C:\Windows"
    return [
        os.path.join(windir, "Fonts", name) for name in ("arial.ttf", "segoeui.ttf", "calibri.ttf", "verdana.ttf", "tahoma.ttf")
    ] + [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", "/Library/Fonts/Arial.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Helvetica.ttc",
    ]


def load_font(px: int):
    """A TrueType font at `px` pixels. Falls back to Pillow's scalable default (Pillow >= 10.1), never the tiny bitmap one."""
    from PIL import ImageFont
    for path in font_candidates():
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, px)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=px)
    except TypeError:     # very old Pillow: no scalable default; callers' OCR assertions will say so clearly
        return ImageFont.load_default()


def scan_image(lines, size=(1700, 700), px=56, origin=(60, 60)):
    """A white RGB image with `lines` of black text, one per row."""
    from PIL import Image, ImageDraw
    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)
    font = load_font(px)
    y = origin[1]
    for line in lines:
        draw.text((origin[0], y), line, fill="black", font=font)
        y += int(px * 1.6)
    return image


INVOICE_LINES = ["INVOICE NUMBER 4815", "Customer: Acme Industrial Supplies", "TOTAL DUE 125.50 EUR"]


def scanned_pdf(path, page_texts, blank_pages=(), size_pt=(612, 300)):
    """A PDF whose pages are page-sized IMAGES of text (no text layer), like a real scan. 1-based `blank_pages` stay empty."""
    import fitz
    doc = fitz.open()
    for number, text in enumerate(page_texts, start=1):
        page = doc.new_page(width=size_pt[0], height=size_pt[1])
        if number in blank_pages:
            continue
        buffer = io.BytesIO()
        scan_image([text], size=(1700, int(1700 * size_pt[1] / size_pt[0])), px=90, origin=(60, 120)).save(buffer, "PNG")
        page.insert_image(page.rect, stream=buffer.getvalue())
    doc.save(str(path))
    doc.close()
    return path


def tesseract_missing_reason() -> str | None:
    """None when real OCR can run here; otherwise why OCR tests must be skipped (never silently passed)."""
    if not _tesseract():
        return "Tesseract is not installed or not found (set TESSERACT_CMD or install it; see docs/OCR_SETUP.md)"
    try:
        import fitz  # noqa: F401
        import pytesseract  # noqa: F401
    except ImportError as exc:
        return f"OCR dependency missing: {exc.name}"
    return None


def make_pdf(pages: list[str]) -> bytes:
    """A minimal valid PDF whose pages each contain the given text (empty string = no text)."""
    objs: list[bytes] = []

    def add(body: bytes) -> int:
        objs.append(body)
        return len(objs)

    add(b"<< /Type /Catalog /Pages 2 0 R >>")                  # 1
    n = len(pages)
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(n))
    add(f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode())   # 2
    add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")  # 3
    for i, text in enumerate(pages):
        content_id = 5 + 2 * i
        add(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {content_id} 0 R /Resources << /Font << /F1 3 0 R >> >> >>".encode())
        safe = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT /F1 12 Tf 72 720 Td ({safe}) Tj ET".encode() if text else b""
        add(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n".encode() + b"0000000000 65535 f \n"
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def make_encrypted_pdf(password: str = "secret") -> bytes:
    from pypdf import PdfReader, PdfWriter
    reader = PdfReader(io.BytesIO(make_pdf(["hidden text"])))
    writer = PdfWriter()
    for p in reader.pages:
        writer.add_page(p)
    writer.encrypt(password)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def make_docx() -> bytes:
    from docx import Document
    d = Document()
    d.add_heading("Quarterly Report", level=1)
    d.add_paragraph("Revenue grew by 12 percent.")
    d.add_heading("Details", level=2)
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = "Region", "Sales"
    t.cell(1, 0).text, t.cell(1, 1).text = "EMEA", "420"
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def make_xlsx(rows_per_sheet=3, sheets=("Sales", "Costs")) -> bytes:
    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    for name in sheets:
        ws = wb.create_sheet(name)
        ws.append(["item", "amount"])
        for i in range(rows_per_sheet):
            ws.append([f"{name}-{i}", i * 10])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def make_pptx() -> bytes:
    from pptx import Presentation
    from pptx.util import Inches
    prs = Presentation()
    s1 = prs.slides.add_slide(prs.slide_layouts[1])
    s1.shapes.title.text = "Roadmap"
    s1.placeholders[1].text = "Launch in Q3"
    s1.notes_slide.notes_text_frame.text = "Mention the pilot customers"
    s2 = prs.slides.add_slide(prs.slide_layouts[5])
    s2.shapes.title.text = "Numbers"
    tbl = s2.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(4), Inches(1)).table
    tbl.cell(0, 0).text, tbl.cell(0, 1).text = "Metric", "Value"
    tbl.cell(1, 0).text, tbl.cell(1, 1).text = "Users", "1500"
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def make_image(fmt="PNG", size=(40, 30)) -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", size, (200, 30, 30)).save(buf, fmt)
    return buf.getvalue()


def make_zip(files: dict, extra=None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
        if extra:
            extra(zf)
    return buf.getvalue()
