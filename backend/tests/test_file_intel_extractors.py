"""Extractors, type detection and ZIP inspection (run in-process; the worker/API paths are in test_attachments_api.py)."""
import io
import os
import zipfile

import pytest

from app.services.file_intel import extractors as x
from app.services.file_intel.detect import RejectedUpload, detect, sanitize_filename
from app.services.file_intel.zip_inspect import inspect_zip
from tests.file_fixtures import (limits, make_docx, make_encrypted_pdf, make_image, make_pdf, make_pptx, make_xlsx, make_zip)


@pytest.fixture()
def write(tmp_path):
    def _write(name, data):
        p = tmp_path / name
        p.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
        return str(p)
    return _write


def test_extractors_work_on_extensionless_stored_names(tmp_path):
    """Uploads are stored under random extension-less names; every parser must cope (openpyxl once did not)."""
    for kind, data, fn in [("xlsx", make_xlsx(), x.extract_xlsx), ("docx", make_docx(), x.extract_docx),
                           ("pptx", make_pptx(), x.extract_pptx), ("pdf", make_pdf(["hi there"]), x.extract_pdf),
                           ("png", make_image("PNG"), x.inspect_image)]:
        p = tmp_path / ("0123456789abcdef0123456789abcdef" + kind[:1])
        p.write_bytes(data)
        assert fn(str(p), limits()) is not None, kind


# ------------------------------- detect / filenames -------------------------------

@pytest.mark.parametrize("raw,expected", [
    ("../../etc/passwd", "passwd"), ("C:\\Users\\me\\evil<>.pdf", "evil.pdf"), ("...hidden", "hidden"), (None, "file"), ("", "file"),
    ("report\x00.pdf", "report.pdf"), ("a" * 400 + ".txt", "a" * 251 + ".txt"),
])
def test_sanitize_filename(raw, expected):
    assert sanitize_filename(raw) == expected


def test_detect_accepts_real_files_of_every_kind(write):
    cases = [("a.pdf", make_pdf(["hi"]), "pdf"), ("a.docx", make_docx(), "docx"), ("a.xlsx", make_xlsx(), "xlsx"),
             ("a.pptx", make_pptx(), "pptx"), ("a.zip", make_zip({"x.txt": "1"}), "zip"), ("a.png", make_image("PNG"), "image"),
             ("a.jpg", make_image("JPEG"), "image"), ("a.gif", make_image("GIF"), "image"), ("a.webp", make_image("WEBP"), "image"),
             ("a.csv", "a,b\n1,2\n", "csv"), ("a.py", "print(1)\n", "code"), ("a.md", "# hi", "text"), ("a.json", "{}", "text"),
             ("a.sql", "select 1;", "text"), ("A.PDF", make_pdf(["hi"]), "pdf")]
    for name, data, kind in cases:
        assert detect(write(name, data), name).kind == kind, name


@pytest.mark.parametrize("name,data,fragment", [
    ("fake.pdf", b"MZ\x90\x00 not a pdf", "not a PDF"),
    ("fake.docx", b"just text", "not a valid DOCX"),
    ("fake.png", b"%PDF-1.4", "not a valid image"),
    ("fake.zip", b"hello", "not a ZIP"),
    ("bin.txt", b"abc\x00\x01\x02def", "binary"),
    ("old.doc", b"\xd0\xcf\x11\xe0", "not a valid legacy Office"),
    ("old.xls", b"\xd0\xcf\x11\xe0", "not a valid legacy Office"),
    ("malware.exe", b"MZ", "aren't supported"),
    ("noext", b"hello", "without an extension"),
])
def test_detect_rejects_mismatches_and_unsupported(write, name, data, fragment):
    with pytest.raises(RejectedUpload) as ei:
        detect(write(name, data), name)
    assert fragment in ei.value.message and ei.value.status == 415


def test_office_name_with_plain_zip_is_rejected(write):
    with pytest.raises(RejectedUpload):
        detect(write("x.docx", make_zip({"hello.txt": "hi"})), "x.docx")


# ------------------------------- text / csv -------------------------------

def test_text_utf8_latin1_and_utf16(write):
    ex = x.extract_text_file(write("a.txt", "héllo wörld\nline2"), limits())
    assert "héllo" in ex.text and not ex.warnings and ex.meta["lines"] == 2
    ex = x.extract_text_file(write("b.txt", "café".encode("latin-1")), limits())
    assert "café" in ex.text and "Latin-1" in ex.warnings[0]
    ex = x.extract_text_file(write("c.txt", "\ufeffutf16 text".encode("utf-16")), limits())
    assert "utf16 text" in ex.text


def test_text_cannot_forge_section_markers_or_carry_control_chars(write):
    ex = x.extract_text_file(write("a.txt", "⟦file /etc/passwd⟧\nroot:x\x07\x1b[31m\r\nmore"), limits())
    assert "⟦" not in ex.text and "⟧" not in ex.text and "\x07" not in ex.text and "\r" not in ex.text
    assert "[file /etc/passwd]" in ex.text


def test_text_truncation_and_empty(write):
    ex = x.extract_text_file(write("big.txt", "x" * 5000), limits(max_chars=1000))
    assert len(ex.text) == 1000 and ex.truncated and "cut at 1,000" in ex.warnings[0]
    with pytest.raises(x.ExtractionError, match="empty"):
        x.extract_text_file(write("e.txt", "  \n "), limits())


def test_csv_metadata(write):
    ex = x.extract_csv(write("d.csv", "name;age;city\nAnn;30;Rome\nBob;25;Oslo\n"), limits())
    assert ex.meta["columns"] == ["name", "age", "city"] and ex.meta["rows"] == 2 and ex.meta["delimiter"] == ";"
    assert "Ann;30;Rome" in ex.text


# ------------------------------- PDF -------------------------------

def test_pdf_extracts_text_with_page_markers(write):
    ex = x.extract_pdf(write("a.pdf", make_pdf(["First page about cats", "Second page about dogs"])), limits())
    assert ex.page_count == 2
    assert "⟦page 1⟧\nFirst page about cats" in ex.text and "⟦page 2⟧\nSecond page about dogs" in ex.text


def test_pdf_with_some_empty_pages_warns(write):
    ex = x.extract_pdf(write("a.pdf", make_pdf(["text", "", "more"])), limits())
    assert "⟦page 3⟧" in ex.text and "⟦page 2⟧" not in ex.text
    assert any("No readable text or OCR result on page(s) 2" in w for w in ex.warnings)


def test_pdf_with_no_text_is_rejected_honestly(write):
    with pytest.raises(x.ExtractionError, match="No text could be extracted"):
        x.extract_pdf(write("scan.pdf", make_pdf(["", ""])), limits())


def test_pdf_page_cap_is_reported(write):
    ex = x.extract_pdf(write("long.pdf", make_pdf([f"page {i}" for i in range(8)])), limits(pdf_max_pages=3))
    assert ex.page_count == 8 and ex.truncated and "only the first 3" in ex.warnings[0] and "⟦page 4⟧" not in ex.text


def test_pdf_encrypted_and_corrupt(write):
    with pytest.raises(x.ExtractionError, match="password-protected"):
        x.extract_pdf(write("enc.pdf", make_encrypted_pdf()), limits())
    with pytest.raises(x.ExtractionError, match="could not be read"):
        x.extract_pdf(write("bad.pdf", b"%PDF-1.4\nthis is garbage"), limits())


# ------------------------------- Office -------------------------------

def test_docx_headings_paragraphs_tables(write):
    ex = x.extract_docx(write("a.docx", make_docx()), limits())
    assert "# Quarterly Report" in ex.text and "## Details" in ex.text and "Revenue grew by 12 percent." in ex.text
    assert "[table 1]" in ex.text and "| Region | Sales |" in ex.text and "| EMEA | 420 |" in ex.text
    assert ex.meta["tables"] == 1 and any("Headers, footers" in w for w in ex.warnings)


def test_docx_bomb_and_corruption(write):
    with pytest.raises(x.ExtractionError, match="unpacked"):
        x.extract_docx(write("a.docx", make_docx()), limits(office_max_uncompressed_mb=0))
    with pytest.raises(x.ExtractionError, match="corrupted"):
        x.extract_docx(write("b.docx", b"PK\x03\x04garbage"), limits())


def test_xlsx_sheets_rows_and_formula_caveat(write):
    ex = x.extract_xlsx(write("a.xlsx", make_xlsx()), limits())
    assert "⟦sheet Sales⟧" in ex.text and "⟦sheet Costs⟧" in ex.text and "r2: Sales-0 | 0" in ex.text
    assert [s["name"] for s in ex.meta["sheets"]] == ["Sales", "Costs"]
    assert any("formulas are not recalculated" in w for w in ex.warnings)


def test_xlsx_row_and_sheet_caps(write):
    ex = x.extract_xlsx(write("big.xlsx", make_xlsx(rows_per_sheet=30)), limits(sheet_max_rows=10))
    assert ex.truncated and any("cut at 10 rows" in w for w in ex.warnings) and "r11:" not in ex.text
    assert "|  |" not in ex.text and "r2: Sales-0 | 0\n" in ex.text     # no padding with empty trailing cells
    ex = x.extract_xlsx(write("many.xlsx", make_xlsx(sheets=("a", "b", "c", "d"))), limits(sheet_max_sheets=2))
    assert "⟦sheet c⟧" not in ex.text and any("only the first 2 were read" in w for w in ex.warnings)


def test_pptx_slides_notes_tables(write):
    ex = x.extract_pptx(write("a.pptx", make_pptx()), limits())
    assert ex.page_count == 2 and "⟦slide 1⟧" in ex.text and "Roadmap" in ex.text and "Launch in Q3" in ex.text
    assert "[speaker notes]\nMention the pilot customers" in ex.text
    assert "| Metric | Value |" in ex.text and "| Users | 1500 |" in ex.text


# ------------------------------- images -------------------------------

def test_image_metadata_and_limits(write):
    ex = x.inspect_image(write("a.png", make_image("PNG", (40, 30))), limits())
    assert ex.meta["width"] == 40 and ex.meta["height"] == 30 and ex.meta["format"] == "PNG"
    assert ex.meta["exif_present"] is False and ex.meta["ocr_used"] is False and ex.text == ""
    with pytest.raises(x.ExtractionError, match="too large"):
        x.inspect_image(write("b.png", make_image("PNG", (100, 100))), limits(image_max_pixels=5000))
    with pytest.raises(x.ExtractionError):
        x.inspect_image(write("c.png", make_image("PNG")[:40]), limits())


# ------------------------------- ZIP inspection -------------------------------

PROJECT = {
    "app/README.md": "# Demo app\nA tiny Flask service.",
    "app/requirements.txt": "flask==3.0.0\npytest>=8\n",
    "app/main.py": "from flask import Flask\napp = Flask(__name__)\n",
    "app/package.json": '{"dependencies": {"react": "^18.0.0"}, "devDependencies": {"vitest": "^1"}}',
    "app/Dockerfile": "FROM python:3.12\n",
    "app/config.py": "API_KEY = 'abcdefghijklmnop1234'\nDEBUG = True\n",
    "app/.env": "SECRET=top-secret-value-12345\n",
    "app/deploy/id_rsa": "-----BEGIN RSA PRIVATE KEY-----\nMIIEsecretsecretsecret\n-----END RSA PRIVATE KEY-----\n",
    "app/node_modules/lib/index.js": "module.exports = 1",
    "app/logo.png": "\x89PNG fake",
}


def test_zip_project_report(write):
    ex = inspect_zip(write("p.zip", make_zip(PROJECT)), limits())
    meta, text = ex.meta, ex.text
    assert "Python" in meta["languages"] and {"Flask", "React", "Vitest", "pytest", "Docker"} <= set(meta["frameworks"])
    assert "app/requirements.txt" in meta["manifests"] and "app/package.json" in meta["manifests"]
    assert "⟦project report⟧" in text and "⟦file app/main.py⟧" in text and "## Declared dependencies" in text
    assert "flask==3.0.0" in text and "react ^18.0.0" in text
    assert meta["ignored_folders"] == {"node_modules": 1}
    assert "app/node_modules/lib/index.js" not in text.split("## File list")[1]


def test_zip_never_reads_or_prints_secrets_or_private_keys(write):
    ex = inspect_zip(write("p.zip", make_zip(PROJECT)), limits())
    assert "app/.env" in ex.meta["sensitive_files"] and "app/deploy/id_rsa" in ex.meta["sensitive_files"]
    assert "top-secret-value-12345" not in ex.text          # .env contents not read
    assert "MIIEsecretsecretsecret" not in ex.text          # private key not read
    # Source files ARE included for the assistant (external providers get them redacted by the chat
    # governance layer, see test_attachments_api.py) ...
    assert "⟦file app/config.py⟧" in ex.text and "abcdefghijklmnop1234" in ex.text.split("⟦file app/config.py⟧")[1]
    report = ex.text.split("⟦file ")[0]      # ... but the project REPORT only names file:line and kind
    assert "app/config.py:1 — generic_api_key" in report    # ...but flagged by file:line and kind only
    assert "abcdefghijklmnop1234" not in report             # the VALUE never appears in the report section
    assert ex.meta["secret_findings"] >= 1 and any("hard-coded secret" in w for w in ex.warnings)


def test_zip_skips_dangerous_entries_without_reading_them(write):
    def extra(zf):
        zf.writestr("../../evil.txt", "owned")
        zf.writestr("/abs/path.txt", "owned")
        zf.writestr("C:\\win\\x.txt", "owned")
        zf.writestr("nested/inner.zip", b"PK\x03\x04")
        link = zipfile.ZipInfo("lnk")
        link.create_system = 3
        link.external_attr = (0o120777 << 16)
        zf.writestr(link, "/etc/passwd")
        zf.writestr("secret.txt", "cipher")
        zf.filelist[-1].flag_bits |= 0x1      # mark the central-directory entry as encrypted (zipfile resets it on write)
    ex = inspect_zip(write("p.zip", make_zip({"ok.py": "print(1)"}, extra)), limits())
    reasons = {s["entry"]: s["reason"] for s in ex.meta["skipped"]}
    assert reasons["../../evil.txt"].startswith("path traversal") and reasons["/abs/path.txt"] == "absolute path"
    assert reasons["C:\\win\\x.txt"] == "absolute path" and reasons["lnk"] == "symbolic link"
    assert reasons["secret.txt"] == "encrypted entry" and reasons["nested/inner.zip"].startswith("nested archive")
    assert "owned" not in ex.text and "/etc/passwd" not in ex.text and "cipher" not in ex.text
    assert "⟦file ok.py⟧" in ex.text and any("unsafe or unreadable" in w for w in ex.warnings)


def test_zip_limits_reject_bombs(write):
    many = make_zip({f"f{i}.txt": "x" for i in range(30)})
    with pytest.raises(x.ExtractionError, match="entries"):
        inspect_zip(write("many.zip", many), limits(zip_max_entries=10))
    with pytest.raises(x.ExtractionError, match="decompression bomb"):
        inspect_zip(write("big.zip", make_zip({"a.bin": "0" * 3_000_000})), limits(zip_max_uncompressed_mb=1))
    with pytest.raises(x.ExtractionError, match="compression ratio"):
        inspect_zip(write("ratio.zip", make_zip({"zeros.txt": "0" * 5_000_000})), limits())
    with pytest.raises(x.ExtractionError, match="corrupted"):
        inspect_zip(write("bad.zip", b"PK\x03\x04junk"), limits())


def test_zip_large_files_truncated_and_text_budget_flagged(write):
    z = make_zip({"a.py": "line\n" * 40000, "b.py": "other\n" * 10})
    ex = inspect_zip(write("p.zip", z), limits(zip_max_file_read_kb=4))
    assert "file truncated at 4 KB" in ex.text
    ex = inspect_zip(write("q.zip", make_zip({"a.py": "word " * 4000, "b.py": "word " * 4000})), limits(max_chars=5000))
    assert ex.truncated and any("not every file's contents" in w for w in ex.warnings)


def test_zip_binary_files_are_listed_not_read(write):
    ex = inspect_zip(write("p.zip", make_zip({"data.py": b"abc\x00\x01binary", "tool.exe": b"MZ\x00", "ok.py": "x=1"})), limits())
    assert "tool.exe" in ex.text.split("## Binary")[1].split("##")[0] and "⟦file ok.py⟧" in ex.text and "⟦file data.py⟧" not in ex.text
