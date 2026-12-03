"""Real-file Milestone 6 regression tests. OCR/conversion tests require system binaries."""
import io
import shutil
import subprocess

import pytest
from PIL import Image

from app.services.file_intel import extractors as x
from app.services.file_intel.detect import detect

from tests.file_fixtures import limits, scan_image


def _scan_image():
    # Shared helper: a real TrueType font on Linux, Windows or macOS (the old hard-coded Linux path left Windows with a
    # bitmap font Tesseract cannot read).
    return scan_image(["INVOICE NUMBER 4815 TOTAL 125.50"], size=(1600, 360), px=64, origin=(40, 100))


def test_real_image_ocr_and_metadata_warning(tmp_path):
    path = tmp_path / "invoice.png"
    _scan_image().save(path)
    result = x.inspect_image(str(path), limits())
    assert "4815" in result.text and result.meta["ocr_used"] is True
    assert result.meta["exif_present"] is False
    assert any("does not visually redact" in warning for warning in result.warnings)


def test_real_scanned_pdf_ocr_preserves_page_reference(tmp_path):
    fitz = pytest.importorskip("fitz")
    image_path = tmp_path / "scan.png"
    _scan_image().save(image_path)
    pdf = fitz.open()
    page = pdf.new_page(width=800, height=180)
    page.insert_image(page.rect, filename=str(image_path))
    path = tmp_path / "scanned.pdf"
    pdf.save(path)
    pdf.close()
    result = x.extract_pdf(str(path), limits())
    assert "⟦page 1⟧" in result.text and "4815" in result.text
    assert result.meta["ocr_pages"] == [1]


def test_real_pdf_table_extraction_has_page_and_structured_rows(tmp_path):
    reportlab = pytest.importorskip("reportlab")
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle
    path = tmp_path / "table.pdf"
    doc = SimpleDocTemplate(str(path), pagesize=letter)
    table = Table([["Region", "Sales"], ["EMEA", "420"], ["APAC", "510"]])
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 1, colors.black), ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey)]))
    doc.build([table])
    result = x.extract_pdf(str(path), limits())
    assert result.meta["table_count"] >= 1
    extracted = result.meta["tables"][0]
    assert extracted["page"] == 1 and extracted["rows"][0][0] == "Region"


def test_legacy_doc_conversion_uses_real_libreoffice_and_preserves_source(tmp_path):
    if not shutil.which("libreoffice"):
        pytest.skip("LibreOffice is not installed")
    from docx import Document
    source = tmp_path / "source.docx"
    document = Document()
    document.add_paragraph("Legacy Word conversion fixture")
    document.save(source)
    out = tmp_path / "converted"
    out.mkdir()
    subprocess.run(["libreoffice", "--headless", "--convert-to", "doc", "--outdir", str(out), str(source)],
                   check=True, capture_output=True, timeout=30)
    legacy = out / "source.doc"
    assert legacy.exists() and detect(str(legacy), "source.doc").kind == "legacy_doc"
    result = x.extract_legacy_office(str(legacy), limits(), "legacy_doc")
    assert "Legacy Word conversion fixture" in result.text
    assert source.exists()  # original DOCX input was not overwritten


def test_legacy_office_rejects_invalid_compound_header(tmp_path):
    path = tmp_path / "broken.doc"
    path.write_bytes(b"\xd0\xcf\x11\xe0\x00\x00\x00\x00")
    with pytest.raises(Exception, match="could not be converted|not a valid legacy"):
        detected = detect(str(path), "broken.doc")
        x.extract_legacy_office(str(path), limits(), detected.kind)


def test_optional_semantic_hybrid_is_thresholded(monkeypatch):
    from app.services.file_intel import retrieval
    from types import SimpleNamespace
    chunks = [SimpleNamespace(text="cat feline", filename="a", label="", attachment_id="1"),
              SimpleNamespace(text="financial statement", filename="b", label="", attachment_id="2")]
    monkeypatch.setattr(retrieval, "_bm25_scores", lambda *_: [0.0, 0.0])
    monkeypatch.setattr(retrieval, "_semantic_scores", lambda *_: [0.9, 0.1])
    scores, mode = retrieval._hybrid_scores(chunks, "kitty")
    assert mode == "hybrid_bm25_local_embedding" and scores[0] > scores[1]


def test_image_transmission_requires_server_opt_in_and_org_consent():
    from app.services.file_intel.image_privacy import can_send_image_pixels
    assert can_send_image_pixels(False, True, True) is False
    assert can_send_image_pixels(True, False, True) is False
    assert can_send_image_pixels(True, True, False) is False
    assert can_send_image_pixels(True, True, True) is True


def test_image_ai_normalization_strips_exif_metadata():
    from app.services.file_intel.image_privacy import normalize_image_for_ai
    import io
    image = Image.new("RGB", (80, 50), "white")
    exif = Image.Exif(); exif[0x010E] = "private description"
    source = io.BytesIO(); image.save(source, format="JPEG", exif=exif)
    cleaned = normalize_image_for_ai(source.getvalue())
    with Image.open(io.BytesIO(cleaned)) as result:
        assert not result.getexif()


def test_tiff_is_detected_by_signature(tmp_path):
    from app.services.file_intel.detect import detect
    path = tmp_path / "scan.tiff"
    Image.new("RGB", (20, 20), "white").save(path, format="TIFF")
    result = detect(str(path), "scan.tiff")
    assert result.kind == "image" and result.content_type == "image/tiff"


def test_legacy_xls_conversion_extracts_real_sheet_values(tmp_path):
    if not shutil.which("libreoffice"):
        pytest.skip("LibreOffice is not installed")
    from openpyxl import Workbook
    source = tmp_path / "ledger.xlsx"
    workbook = Workbook(); sheet = workbook.active; sheet.title = "Ledger"
    sheet.append(["Account", "Balance"]); sheet.append(["Cash", 1250])
    workbook.save(source)
    out = tmp_path / "converted"; out.mkdir()
    subprocess.run([shutil.which("libreoffice") or shutil.which("soffice"), "--headless", "--convert-to", "xls",
                    "--outdir", str(out), str(source)], check=True, capture_output=True, timeout=30)
    legacy = out / "ledger.xls"
    assert detect(str(legacy), "ledger.xls").kind == "legacy_xls"
    result = x.extract_legacy_office(str(legacy), limits(), "legacy_xls")
    assert "Cash" in result.text and "1250" in result.text


def test_legacy_ppt_conversion_extracts_real_slide_text(tmp_path):
    if not shutil.which("libreoffice"):
        pytest.skip("LibreOffice is not installed")
    from pptx import Presentation
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[5])
    slide.shapes.title.text = "Legacy Roadmap"
    source = tmp_path / "roadmap.pptx"; presentation.save(source)
    out = tmp_path / "converted"; out.mkdir()
    subprocess.run([shutil.which("libreoffice") or shutil.which("soffice"), "--headless", "--convert-to", "ppt",
                    "--outdir", str(out), str(source)], check=True, capture_output=True, timeout=30)
    legacy = out / "roadmap.ppt"
    assert detect(str(legacy), "roadmap.ppt").kind == "legacy_ppt"
    result = x.extract_legacy_office(str(legacy), limits(), "legacy_ppt")
    assert "Legacy Roadmap" in result.text
