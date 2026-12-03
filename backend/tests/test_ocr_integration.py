"""OCR integration tests.

These drive REAL OCR: real files go through the HTTP upload endpoint, the isolated worker subprocess, text storage,
page-aware indexing, per-attachment and per-conversation search, and the chat context handed to the model. Nothing about
Tesseract, PyMuPDF or the worker is mocked. The only substitutes are a deliberately hanging stand-in for the tesseract
binary (to exercise timeouts) and a controllable clock (to exercise the OCR time budget deterministically).

Tests that need the real engine are skipped, with the reason shown, when Tesseract/PyMuPDF are unavailable.
Tests marked "simulated" run the Windows code paths on any OS by switching winproc.is_windows(); they prove the logic, not
that Windows behaves accordingly.
"""
import io
import json
import os
import stat
import sys
import tempfile
import threading
import time
from types import SimpleNamespace

import pytest

from app.config import settings
from app.services import winproc
from app.services.file_intel import extract, ocr_locator
from app.services.file_intel import extractors as x
from tests.file_fixtures import (INVOICE_LINES, limits, scan_image, scanned_pdf, tesseract_missing_reason)
from tests.test_chat_api import fake, headers, mk_conv, names, parse_sse, send  # noqa: F401 (fixtures)

_REASON = tesseract_missing_reason()
needs_ocr = pytest.mark.skipif(_REASON is not None, reason=_REASON or "")


@pytest.fixture(autouse=True)
def upload_dir(tmp_path, monkeypatch):
    d = tmp_path / "uploads"
    monkeypatch.setattr(settings, "upload_dir", str(d))
    return d


@pytest.fixture()
def conv(client, headers):
    return mk_conv(client, headers)["id"]


def up(client, h, cid, name, data):
    return client.post(f"/api/conversations/{cid}/attachments", headers=h, files={"file": (name, data, "application/octet-stream")})


def stored_files(upload_dir):
    return sorted(p.name for p in upload_dir.glob("*")) if upload_dir.exists() else []


def png_bytes(image):
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def pdf_bytes(tmp_path, texts, **kw):
    path = tmp_path / "scan.pdf"
    scanned_pdf(path, texts, **kw)
    return path.read_bytes()


def last_user(fake_provider):
    return fake_provider.calls[-1]["messages"][-1]


def search(client, h, att_id, q):
    r = client.get(f"/api/attachments/{att_id}/search", params={"q": q}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


# =====================================================================================================================
# 1. upload -> worker OCR -> stored text -> index -> search -> chat   (real HTTP, real worker, real Tesseract)
# =====================================================================================================================

@needs_ocr
def test_image_upload_is_ocrd_stored_with_line_structure_and_searchable(client, headers, conv):
    r = up(client, headers, conv, "invoice.png", png_bytes(scan_image(INVOICE_LINES)))
    assert r.status_code == 201, r.text
    att = r.json()
    assert att["kind"] == "image" and att["text_chars"] > 0
    assert att["meta"]["ocr_used"] is True and att["meta"]["ocr_status"] == "ok" and att["meta"]["ocr_confidence"] > 0.5
    text = client.get(f"/api/attachments/{att['id']}/text", headers=headers).json()["text"]
    lines = [ln.strip() for ln in text.splitlines()]
    assert "INVOICE NUMBER 4815" in lines                       # the line survived as a line, not one run-on string
    assert len([ln for ln in lines if ln and not ln.startswith("⟦")]) >= 3
    hits = search(client, headers, att["id"], "4815")
    assert hits and "4815" in hits[0]["snippet"] and hits[0]["label"] == "image OCR"
    # conversation-wide search reaches OCR text too
    wide = client.get(f"/api/conversations/{conv}/attachments/search", params={"q": "Acme Industrial"}, headers=headers)
    assert wide.status_code == 200 and wide.json() and "Acme" in wide.json()[0]["snippet"]


@needs_ocr
def test_scanned_pdf_upload_keeps_page_provenance_in_search_and_ui_metadata(client, headers, conv, tmp_path):
    data = pdf_bytes(tmp_path, ["ZEBRA 111 alpha", "QUOKKA 222 beta", "FALCON 333 gamma"])
    r = up(client, headers, conv, "scan.pdf", data)
    assert r.status_code == 201, r.text
    att = r.json()
    assert att["kind"] == "pdf" and att["page_count"] == 3
    meta = att["meta"]
    assert meta["ocr_pages"] == [1, 2, 3] and meta["ocr_status"] == "ok"
    assert meta["ocr_used"] is True and meta["ocr_confidence"] == meta["ocr_confidence_average"] > 0.5   # keys the UI reads
    hits = search(client, headers, att["id"], "QUOKKA")
    assert hits and "page 2" in hits[0]["label"] and "page 1" not in hits[0]["label"]
    assert "FALCON" in client.get(f"/api/attachments/{att['id']}/text", headers=headers).json()["text"]


@needs_ocr
def test_ocr_text_from_a_scanned_pdf_reaches_the_model_as_untrusted_data(client, headers, conv, fake, tmp_path):
    att = up(client, headers, conv, "scan.pdf", pdf_bytes(tmp_path, ["The vault code is PINEAPPLE 9042"])).json()
    ev = parse_sse(send(client, headers, conv, "What is the vault code?", attachment_ids=[att["id"]]).text)
    assert names(ev)[-1] == "done"
    content = last_user(fake).content
    assert f'<attachment id="{att["id"]}" name="scan.pdf" kind="pdf">' in content
    assert "PINEAPPLE" in content and "9042" in content
    assert "untrusted DATA" in fake.calls[0]["system"]
    stored = client.get(f"/api/conversations/{conv}", headers=headers).json()["messages"][0]["content"]
    assert "PINEAPPLE" not in stored                              # OCR text is context, never saved into the message


@needs_ocr
def test_ocr_text_from_an_image_reaches_the_model(client, headers, conv, fake):
    up(client, headers, conv, "invoice.png", png_bytes(scan_image(INVOICE_LINES)))
    ev = parse_sse(send(client, headers, conv, "What is the invoice number?").text)
    assert names(ev)[-1] == "done"
    assert "4815" in last_user(fake).content


@needs_ocr
def test_exif_rotated_phone_photo_is_read_upright(client, headers, conv):
    from PIL import Image
    upright = scan_image(INVOICE_LINES, size=(1800, 700), px=60)
    sideways = upright.rotate(90, expand=True)                  # pixels stored sideways ...
    exif = Image.Exif()
    exif[0x0112] = 6                                            # ... EXIF says "rotate 90 clockwise to display"
    buffer = io.BytesIO()
    sideways.save(buffer, "JPEG", exif=exif, quality=95)
    r = up(client, headers, conv, "phone.jpg", buffer.getvalue())
    assert r.status_code == 201, r.text
    assert search(client, headers, r.json()["id"], "4815")


@needs_ocr
def test_multipage_tiff_every_page_is_indexed_with_its_own_label(client, headers, conv):
    words = {1: "ALBATROSS", 2: "BUMBLEBEE", 3: "CORMORANT"}                  # distinct real words: robust against OCR noise
    pages = [scan_image([f"SCANNED SHEET {n} {words[n]}"], size=(1700, 400), px=70) for n in (1, 2, 3)]
    buffer = io.BytesIO()
    pages[0].save(buffer, "TIFF", save_all=True, append_images=pages[1:], compression="tiff_adobe_deflate")   # scanners compress; also stays under the 5 MB image cap
    r = up(client, headers, conv, "scan.tiff", buffer.getvalue())
    assert r.status_code == 201, r.text
    att = r.json()
    assert att["meta"]["frames"] == 3 and att["meta"]["ocr_pages"] == [1, 2, 3]
    for n in (1, 2, 3):
        hits = search(client, headers, att["id"], words[n])
        assert hits and f"page {n}" in hits[0]["label"], (n, hits)


# =====================================================================================================================
# 2. limits enforced through the real upload path (settings -> limits -> worker)
# =====================================================================================================================

@needs_ocr
def test_ocr_page_limit_is_enforced_and_the_remainder_is_reported_not_dropped(client, headers, conv, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "ocr_max_pages", 2)
    data = pdf_bytes(tmp_path, ["FIRSTPAGE alpha", "SECONDPAGE beta", "THIRDPAGE gamma", "FOURTHPAGE delta"])
    r = up(client, headers, conv, "scan.pdf", data)
    assert r.status_code == 201, r.text                         # the upload still succeeds: partial text beats losing the file
    att = r.json()
    assert att["meta"]["ocr_pages"] == [1, 2] and att["meta"]["ocr_pages_skipped"] == [3, 4]
    assert att["meta"]["ocr_status"] == "partial" and att["truncated"] is True
    assert any("limited to 2 pages" in w and "3, 4" in w for w in att["warnings"]), att["warnings"]
    assert search(client, headers, att["id"], "SECONDPAGE") and not search(client, headers, att["id"], "THIRDPAGE")


@needs_ocr
def test_ocr_time_budget_stops_cleanly_and_keeps_pages_already_read(tmp_path, monkeypatch):
    path = scanned_pdf(tmp_path / "scan.pdf", ["ONEWORD first", "TWOWORD second", "THREEWORD third"])
    clock = SimpleNamespace(now=1000.0, monotonic=lambda: clock.now)
    real = x._ocr_image

    def slow(*a, **k):                                           # real OCR, then pretend it took 100 s
        result = real(*a, **k)
        clock.now += 100
        return result
    monkeypatch.setattr(x, "time", clock)
    monkeypatch.setattr(x, "_ocr_image", slow)
    result = x.extract_pdf(str(path), limits(ocr_time_budget_seconds=30))
    assert "ONEWORD" in result.text and "TWOWORD" not in result.text
    assert result.meta["ocr_pages"] == [1] and result.meta["ocr_pages_skipped"] == [2, 3] and result.meta["ocr_status"] == "partial"
    assert result.truncated and any("time budget" in w and "2, 3" in w for w in result.warnings)


@needs_ocr
def test_pixel_cap_bounds_rasterization_of_a_hostile_page_size(tmp_path):
    import fitz
    path = tmp_path / "huge.pdf"
    doc = fitz.open()
    doc.new_page(width=14400, height=14400)                     # 200 in square; the file itself is a few hundred bytes
    doc.save(str(path))
    doc.close()
    cap = 4_000_000
    doc = fitz.open(str(path))
    image, scale = x._render_pdf_page(doc, 0, cap)
    doc.close()
    assert image.width * image.height <= cap * 1.01 and scale < 0.2          # sqrt(4e6 / 14400**2) = 0.139; without the cap this is ~466 million pixels
    t0 = time.monotonic()
    with pytest.raises(x.ExtractionError) as err:
        x.extract_pdf(str(path), limits(ocr_max_pixels=cap))
    assert "contain no readable text" in str(err.value) and "Install Tesseract" not in str(err.value)   # honest, not a misleading hint
    assert time.monotonic() - t0 < 30


def test_oversized_image_is_downscaled_before_ocr():
    from PIL import Image
    big = Image.new("RGB", (6000, 5000), "white")
    small, scale = x._prepare_ocr_image(big, 4_000_000)
    assert small.width * small.height <= 4_000_000 and 0 < scale < 1
    same, scale = x._prepare_ocr_image(Image.new("RGB", (100, 80), "white"), 4_000_000)
    assert same.size == (100, 80) and scale == 1.0


@needs_ocr
def test_hostile_language_setting_cannot_inject_tesseract_options():
    image = scan_image(INVOICE_LINES)
    result = x._ocr_image(image, "eng", 30, limits()["tesseract_cmd"])
    assert "4815" in result[0]
    safe = x._ocr_settings({"ocr_languages": "eng --psm 0", "cpu_seconds": 30})
    assert safe["lang"] == "eng"
    from pydantic import ValidationError
    from app.config import Settings
    for bad in ("eng;calc", "eng --oem 0", "../x", "", "e"):
        with pytest.raises(ValidationError):
            Settings(ocr_languages=bad)


@needs_ocr
def test_missing_language_pack_is_reported_as_such(tmp_path):
    path = tmp_path / "invoice.png"
    scan_image(INVOICE_LINES).save(path)
    result = x.inspect_image(str(path), limits(ocr_languages="zzzqq"))
    assert result.meta["ocr_used"] is False and result.meta["ocr_status"] in ("language_missing", "unavailable")
    assert any("OCR" in w and ("language" in w or "unavailable" in w) for w in result.warnings)


# =====================================================================================================================
# 3. Tesseract unavailable: honest behaviour end to end
# =====================================================================================================================

def test_configured_but_wrong_tesseract_path_is_not_silently_replaced_by_path(client, headers, conv, tmp_path, monkeypatch):
    bogus = str(tmp_path / "no" / "such" / "tesseract")
    monkeypatch.setattr(settings, "tesseract_cmd", bogus)
    assert extract.limits_from_settings()["tesseract_cmd"] == bogus     # passed through, so OCR reports "unavailable"
    r = up(client, headers, conv, "invoice.png", png_bytes(scan_image(INVOICE_LINES)))
    assert r.status_code == 201, r.text                                 # an image without OCR text is still a valid upload
    att = r.json()
    assert att["meta"]["ocr_used"] is False and att["meta"]["ocr_status"] == "unavailable"
    assert any("OCR is unavailable" in w for w in att["warnings"]), att["warnings"]


def test_scanned_pdf_without_working_ocr_is_rejected_with_an_accurate_reason(client, headers, conv, tmp_path, monkeypatch, upload_dir):
    pytest.importorskip("fitz")
    monkeypatch.setattr(settings, "tesseract_cmd", str(tmp_path / "no" / "such" / "tesseract"))
    r = up(client, headers, conv, "scan.pdf", pdf_bytes(tmp_path, ["NEEDS OCR page"]))
    assert r.status_code == 422
    assert "No text could be extracted" in r.text and "OCR is unavailable" in r.text
    assert stored_files(upload_dir) == []                               # rejected upload leaves nothing on disk


# =====================================================================================================================
# 4. concurrency cap -> HTTP 503
# =====================================================================================================================

def test_saturated_workers_answer_503_with_retry_after_and_leave_nothing_behind(client, headers, conv, monkeypatch, upload_dir):
    gate = threading.BoundedSemaphore(1)
    gate.acquire()                                                      # the only worker slot is busy
    monkeypatch.setattr(extract, "_slots", gate)
    monkeypatch.setattr(settings, "extract_queue_seconds", 0)
    r = up(client, headers, conv, "notes.txt", b"hello")
    assert r.status_code == 503 and "busy" in r.json()["detail"].lower() and r.headers["retry-after"] == "10"
    assert stored_files(upload_dir) == []
    gate.release()                                                      # capacity returns: the same upload now works
    assert up(client, headers, conv, "notes.txt", b"hello").status_code == 201


def test_extraction_busy_is_an_extraction_error_and_slots_are_released_after_failures(tmp_path, monkeypatch):
    assert issubclass(extract.ExtractionBusy, x.ExtractionError)
    gate = threading.BoundedSemaphore(1)
    monkeypatch.setattr(extract, "_slots", gate)
    with pytest.raises(x.ExtractionError):
        extract.extract_file("text", str(tmp_path / "does-not-exist.txt"))
    assert gate.acquire(blocking=False), "a failed extraction must release its worker slot"
    gate.release()


def test_concurrent_extractions_never_exceed_the_cap(tmp_path, monkeypatch):
    monkeypatch.setattr(extract, "_slots", threading.BoundedSemaphore(2))
    monkeypatch.setattr(settings, "extract_queue_seconds", 120)
    running = {"now": 0, "peak": 0}
    lock = threading.Lock()
    real = extract._run_worker

    def watched(*a, **k):
        with lock:
            running["now"] += 1
            running["peak"] = max(running["peak"], running["now"])
        try:
            time.sleep(0.2)
            return real(*a, **k)
        finally:
            with lock:
                running["now"] -= 1
    monkeypatch.setattr(extract, "_run_worker", watched)
    f = tmp_path / "a.txt"
    f.write_text("hello")
    threads = [threading.Thread(target=extract.extract_file, args=("text", str(f))) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert running["peak"] == 2


# =====================================================================================================================
# 5. worker timeout + temporary-file cleanup (real worker process, stand-in for the tesseract binary)
# =====================================================================================================================

def fake_tesseract(tmp_path, record, sleep_seconds=120, hang_on_version=False):
    """A stand-in 'tesseract' that answers --version like the real one, but on an OCR call records its input-file argument
    and its pid, then hangs. `hang_on_version` makes even --version hang (a wedged binary)."""
    body = (f"import os, sys, time\n"
            f"if sys.argv[1:2] in (['--version'], ['--list-langs']):\n"
            f"    if {hang_on_version!r}:\n"
            f"        time.sleep({sleep_seconds})\n"
            f"    print('tesseract 5.3.0')\n"
            f"    sys.exit(0)\n"
            f"open({str(record)!r}, 'a').write(sys.argv[1] + '\\t' + str(os.getpid()) + '\\n')\n"
            f"time.sleep({sleep_seconds})\n")
    script = tmp_path / "fake_tesseract.py"
    script.write_text(body)
    if os.name == "nt":
        launcher = tmp_path / "fake_tesseract.cmd"
        launcher.write_text(f'@"{sys.executable}" "{script}" %*\r\n')
    else:
        launcher = tmp_path / "fake_tesseract"
        launcher.write_text(f"#!{sys.executable}\n{body}")
        launcher.chmod(launcher.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
    return str(launcher)


def leftovers(before):
    tmp = tempfile.gettempdir()
    return sorted(n for n in set(os.listdir(tmp)) - before if n.startswith(("tess_", "lg-extract-")))


def alive(pid):
    """True while the process is really running. A zombie (killed, but not yet reaped by its new parent) counts as dead."""
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:
        with open(f"/proc/{pid}/status") as status:
            for line in status:
                if line.startswith("State:"):
                    return "Z" not in line.split()[1]
    except OSError:
        pass
    return True


@pytest.fixture()
def image_file(tmp_path):
    path = tmp_path / "invoice.png"
    scan_image(INVOICE_LINES).save(path)
    return str(path)


def test_hung_tesseract_is_cut_off_by_the_per_page_timeout_and_reported(tmp_path, image_file):
    record = tmp_path / "calls.txt"
    before = set(os.listdir(tempfile.gettempdir()))
    t0 = time.monotonic()
    result = extract.extract_file("image", image_file, limits=limits(tesseract_cmd=fake_tesseract(tmp_path, record), ocr_page_timeout_seconds=2),
                                  timeout=60)
    assert time.monotonic() - t0 < 30                                  # the 120 s hang was ended after ~2 s, not waited out
    assert result.meta["ocr_used"] is False and result.meta["ocr_status"] == "partial"
    assert result.meta["ocr_errors"] == [{"page": 1, "error": "timeout"}]
    assert any("timed out" in w for w in result.warnings)
    pid = int(record.read_text().split()[1])
    assert not alive(pid) or os.name == "nt", "the hung tesseract process must be killed, not orphaned"
    assert leftovers(before) == []


def test_a_wedged_tesseract_version_check_cannot_stall_the_worker(tmp_path, image_file):
    """pytesseract's own first-use `--version` call has no timeout; ours is bounded, so the per-page limit still holds."""
    record = tmp_path / "calls.txt"
    t0 = time.monotonic()
    result = extract.extract_file("image", image_file, timeout=60,
                                  limits=limits(tesseract_cmd=fake_tesseract(tmp_path, record, hang_on_version=True), ocr_page_timeout_seconds=2))
    assert time.monotonic() - t0 < 30
    assert result.meta["ocr_used"] is False and result.meta["ocr_errors"] == [{"page": 1, "error": "timeout"}]


def test_hard_killed_worker_leaves_no_temp_files_and_no_orphan_engine(tmp_path, image_file):
    """The parent's hard timeout kills the worker mid-OCR. The OCR engine's temporary page image (the user's rendered page)
    used to be written to the shared system temp and survive; it must now live in the per-job directory and vanish with it.

    The OCR budget is deliberately disabled in the payload so the parent kill, not the worker's own timeout, ends the job.
    """
    record = tmp_path / "calls.txt"
    lim = limits(tesseract_cmd=fake_tesseract(tmp_path, record), ocr_time_budget_seconds=600, ocr_page_timeout_seconds=600)
    payload = json.dumps({"kind": "image", "path": image_file, "limits": lim})
    before = set(os.listdir(tempfile.gettempdir()))
    with pytest.raises(x.ExtractionError, match="took longer than 8 seconds"):
        extract._run_worker("image", payload, lim, 8, time.monotonic())
    lines = record.read_text().split()
    assert lines, "the worker never reached the OCR engine; the test would prove nothing"
    temp_input, pid = lines[0], int(lines[1])
    assert os.path.basename(os.path.dirname(temp_input)).startswith("lg-extract-"), temp_input   # inside the per-job dir ...
    assert not os.path.exists(temp_input) and not os.path.exists(os.path.dirname(temp_input))    # ... and gone after the kill
    assert leftovers(before) == []
    time.sleep(0.5)
    assert not alive(pid) or os.name == "nt", "the OCR engine process was orphaned by the kill"


# =====================================================================================================================
# 6. Windows: locator + worker environment (simulated on any OS; NOT proof of behaviour on Windows)
# =====================================================================================================================

@pytest.fixture()
def fake_windows(monkeypatch, tmp_path):
    monkeypatch.setattr(winproc, "is_windows", lambda: True)
    for name in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)", "LOCALAPPDATA"):
        monkeypatch.delenv(name, raising=False)
    empty = tmp_path / "emptybin"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))                              # tesseract is NOT on PATH, as with a default install
    return tmp_path


def make_exe(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("stub")
    path.chmod(0o755)
    return path


def test_locator_finds_the_default_windows_install_when_it_is_not_on_path(fake_windows, monkeypatch):
    exe = make_exe(fake_windows / "Program Files" / "Tesseract-OCR" / "tesseract.exe")
    monkeypatch.setenv("ProgramFiles", str(fake_windows / "Program Files"))
    assert ocr_locator.find_tesseract(None) == str(exe.resolve())


def test_locator_checks_x86_and_per_user_install_folders(fake_windows, monkeypatch):
    exe = make_exe(fake_windows / "Users" / "me" / "AppData" / "Local" / "Programs" / "Tesseract-OCR" / "tesseract.exe")
    monkeypatch.setenv("LOCALAPPDATA", str(fake_windows / "Users" / "me" / "AppData" / "Local"))
    assert ocr_locator.find_tesseract(None) == str(exe.resolve())
    x86 = make_exe(fake_windows / "pf86" / "Tesseract-OCR" / "tesseract.exe")
    monkeypatch.delenv("LOCALAPPDATA")
    monkeypatch.setenv("ProgramFiles(x86)", str(fake_windows / "pf86"))
    assert ocr_locator.find_tesseract(None) == str(x86.resolve())


def test_locator_configured_path_wins_accepts_missing_extension_and_never_falls_back(fake_windows, monkeypatch):
    default = make_exe(fake_windows / "Program Files" / "Tesseract-OCR" / "tesseract.exe")
    monkeypatch.setenv("ProgramFiles", str(fake_windows / "Program Files"))
    custom = make_exe(fake_windows / "tools" / "tesseract.exe")
    assert ocr_locator.find_tesseract(str(custom)) == str(custom.resolve())
    assert ocr_locator.find_tesseract(f'"{custom}"') == str(custom.resolve())                    # quotes from a .env value
    assert ocr_locator.find_tesseract(str(custom.with_suffix(""))) == str(custom.resolve())      # ".exe" omitted
    assert ocr_locator.find_tesseract(str(fake_windows / "typo" / "tesseract.exe")) is None      # a typo is NOT replaced by `default`
    assert default.exists()


def test_locator_prefers_path_over_default_install_folder(fake_windows, monkeypatch):
    make_exe(fake_windows / "Program Files" / "Tesseract-OCR" / "tesseract.exe")
    monkeypatch.setenv("ProgramFiles", str(fake_windows / "Program Files"))
    on_path = make_exe(fake_windows / "emptybin" / "tesseract")
    assert ocr_locator.find_tesseract(None) == str(on_path.resolve())


def test_worker_environment_on_windows_has_temp_and_process_essentials_but_no_secrets(fake_windows, monkeypatch):
    for key, value in {"SYSTEMROOT": r"C:\\Windows", "SYSTEMDRIVE": "C:", "WINDIR": r"C:\\Windows", "COMSPEC": r"C:\\Windows\\System32\\cmd.exe",
                       "PATHEXT": ".COM;.EXE;.BAT;.CMD", "TEMP": r"C:\\Users\\me\\AppData\\Local\\Temp", "JWT_SECRET": "SENTINEL-JWT",
                       "DATABASE_URL": "postgresql://u:SENTINEL-DB@h/db"}.items():
        monkeypatch.setenv(key, value)
    job = str(fake_windows / "lg-extract-job")
    env = extract._clean_env(job, {"tessdata_prefix": r"D:\\tessdata"})
    assert env["TEMP"] == env["TMP"] == env["TMPDIR"] == job            # nothing is written to the shared system temp
    assert all(env[k] for k in ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "PATH"))
    assert env["TESSDATA_PREFIX"] == r"D:\\tessdata"
    assert "SENTINEL" not in json.dumps(env)


def test_worker_environment_only_sets_tessdata_prefix_when_configured(tmp_path):
    assert "TESSDATA_PREFIX" not in extract._clean_env(str(tmp_path), {})
    assert extract._clean_env(str(tmp_path), {"tessdata_prefix": "/x"})["TESSDATA_PREFIX"] == "/x"


@needs_ocr
def test_worker_finds_tesseract_without_it_being_on_the_workers_path(tmp_path, image_file, monkeypatch):
    """The server resolves the absolute path and hands it over; the worker's PATH is irrelevant."""
    exe = ocr_locator.find_tesseract(None)
    assert exe and os.path.isabs(exe)
    monkeypatch.setenv("PATH", str(tmp_path / "nothing-here") if os.name != "nt" else os.environ.get("SystemRoot", r"C:\\Windows") + r"\\System32")
    result = extract.extract_file("image", image_file, limits=limits(tesseract_cmd=exe))
    assert "4815" in result.text and result.meta["ocr_status"] == "ok"


@needs_ocr
def test_probe_reports_version_and_languages():
    info = ocr_locator.probe(ocr_locator.find_tesseract(None))
    assert info["error"] is None and info["version"].lower().startswith("tesseract") and "eng" in info["languages"]
    assert ocr_locator.missing_languages("eng+deu", ["eng", "osd"]) == ["deu"]
