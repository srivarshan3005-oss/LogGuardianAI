"""Verify OCR the way the server will actually run it.

    python -m app.services.file_intel.ocr_selftest        (run from the backend folder, venv active)

It reads the same settings as the server (backend/.env), resolves Tesseract with the same locator, then pushes a generated
image and a generated scanned PDF through ``extract_file`` - the real isolated worker process with its minimal
environment - and checks that the text comes back. It also repeats the image with PATH stripped, which proves the worker
does not depend on Tesseract being on PATH. Exit code 0 = everything passed, 1 = something failed (each FAIL says why).
"""
from __future__ import annotations

import io
import os
import sys
import tempfile

from app.config import settings
from app.services.file_intel import ocr_locator
from app.services.file_intel.extract import extract_file, limits_from_settings
from app.services.file_intel.extractors import ExtractionError

SAMPLE = "INVOICE NUMBER 4815"
_FONTS = [os.path.join(os.environ.get("WINDIR") or os.environ.get("SystemRoot") or r"C:\Windows", "Fonts", n)
          for n in ("arial.ttf", "segoeui.ttf", "calibri.ttf", "verdana.ttf")] + [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", "/Library/Fonts/Arial.ttf"]


def _sample_image():
    from PIL import Image, ImageDraw, ImageFont
    font = None
    for path in _FONTS:
        if os.path.exists(path):
            try:
                font = ImageFont.truetype(path, 72)
                break
            except OSError:
                continue
    if font is None:
        font = ImageFont.load_default(size=72)
    image = Image.new("RGB", (1500, 300), "white")
    ImageDraw.Draw(image).text((50, 90), SAMPLE, fill="black", font=font)
    return image


def main() -> int:
    outcomes: list[bool] = []

    def check(name: str, ok: bool, detail: str = "") -> bool:
        print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  -  {detail}" if detail else ""))
        outcomes.append(ok)
        return ok

    print(f"Python {sys.version.split()[0]} on {sys.platform}")
    for module in ("PIL", "pytesseract", "fitz", "pypdf", "pdfplumber"):
        try:
            mod = __import__(module)
            check(f"import {module}", True, str(getattr(mod, "__version__", getattr(mod, "VersionBind", ""))))
        except ImportError as exc:
            check(f"import {module}", False, f"{exc}  (pip install -r requirements.txt)")

    configured = settings.tesseract_cmd.strip()
    exe = ocr_locator.find_tesseract(configured)
    if not check("locate tesseract", exe is not None,
                 exe or (f"TESSERACT_CMD={configured!r} does not point to a runnable file" if configured else
                         "not on PATH and not in the standard install folders; set TESSERACT_CMD in backend/.env")):
        print("\nCannot continue without Tesseract.")
        return 1
    source = "TESSERACT_CMD" if configured else ("PATH" if exe and __import__("shutil").which("tesseract") else "standard install folder")
    print(f"        found via {source}: {exe}")
    info = ocr_locator.probe(exe)
    check("tesseract runs", info["error"] is None and bool(info["version"]), info["version"] or info["error"] or "")
    missing = ocr_locator.missing_languages(settings.ocr_languages, info["languages"])
    check(f"language data for OCR_LANGUAGES={settings.ocr_languages}", not missing,
          "all installed" if not missing else f"missing: {', '.join(missing)} (installed: {', '.join(info['languages']) or 'none'})")
    print(f"        worker will be told to run: {limits_from_settings()['tesseract_cmd']}")

    tmp_before = set(os.listdir(tempfile.gettempdir()))
    with tempfile.TemporaryDirectory(prefix="lg-selftest-") as work:
        png = os.path.join(work, "invoice.png")
        _sample_image().save(png)
        try:
            result = extract_file("image", png)
            check("image OCR through the isolated worker", SAMPLE.split()[-1] in result.text,
                  f"status={result.meta.get('ocr_status')} text={result.text.strip()[:60]!r}")
        except ExtractionError as exc:
            check("image OCR through the isolated worker", False, str(exc))

        try:
            import fitz
            doc = fitz.open()
            page = doc.new_page(width=612, height=240)
            buffer = io.BytesIO()
            _sample_image().save(buffer, "PNG")
            page.insert_image(page.rect, stream=buffer.getvalue())
            pdf = os.path.join(work, "scan.pdf")
            doc.save(pdf)
            doc.close()
            result = extract_file("pdf", pdf)
            check("scanned-PDF OCR through the isolated worker", "4815" in result.text and result.meta.get("ocr_pages") == [1],
                  f"status={result.meta.get('ocr_status')} pages={result.meta.get('ocr_pages')} confidence={result.meta.get('ocr_confidence')}")
        except ExtractionError as exc:
            check("scanned-PDF OCR through the isolated worker", False, str(exc))
        except ImportError:
            check("scanned-PDF OCR through the isolated worker", False, "PyMuPDF (fitz) is not installed")

        saved_path = os.environ.get("PATH", "")
        try:
            os.environ["PATH"] = (os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")
                                  if os.name == "nt" else os.path.join(work, "empty"))
            result = extract_file("image", png, limits={**limits_from_settings(), "tesseract_cmd": exe})
            check("worker does not need Tesseract on PATH", SAMPLE.split()[-1] in result.text, f"PATH was reduced to {os.environ['PATH']}")
        except ExtractionError as exc:
            check("worker does not need Tesseract on PATH", False, str(exc))
        finally:
            os.environ["PATH"] = saved_path

    leaked = sorted(n for n in set(os.listdir(tempfile.gettempdir())) - tmp_before if n.startswith(("tess_", "lg-extract-")))
    check("no OCR temp files left in the system temp folder", not leaked, ", ".join(leaked))

    failed = outcomes.count(False)
    print(f"\n{len(outcomes) - failed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
