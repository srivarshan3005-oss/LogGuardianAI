# OCR setup

LogGuardianAI reads scanned PDF pages and images with **Tesseract**, run by the existing isolated extraction worker. OCR text
goes through the normal pipeline: it is stored with the attachment, split into page-labelled chunks, searchable (per
attachment and per conversation) and supplied to the chat model as untrusted data.

## Verify your installation (any OS)

From the `backend` folder with the virtual environment active:

```
python -m app.services.file_intel.ocr_selftest
```

It uses the same settings and the same Tesseract lookup as the server, sends a generated image and a generated scanned PDF
through the real isolated worker, repeats the image with PATH stripped (the worker must not need Tesseract on PATH) and
checks that no OCR temp files are left behind. Every `FAIL` line says what to fix. Exit code 0 = all passed.

## Windows

1. Install Tesseract (the UB Mannheim Windows build is commonly used). The default folder is
   `C:\Program Files\Tesseract-OCR`. Install extra language packs with the installer if you need them.
2. **You do not have to put Tesseract on PATH.** The server finds it in this order: `TESSERACT_CMD` (if set), PATH, then
   `%ProgramFiles%`, `%ProgramFiles(x86)%` and `%LOCALAPPDATA%\Programs` + `\Tesseract-OCR\tesseract.exe`. It resolves the
   absolute path itself and hands it to the worker, whose environment is deliberately minimal.
3. If Tesseract lives elsewhere, set it in `backend\.env`:
   `TESSERACT_CMD=C:\Tools\Tesseract-OCR\tesseract.exe`. A value that does not exist is **not** silently replaced by
   another Tesseract; OCR is reported as unavailable so the typo is visible.
4. Restart the backend after changing `.env`, then run the self-test above.

LibreOffice (only for legacy `.doc/.xls/.ppt` conversion) is still looked up through PATH; this change does not cover it.

Windows has no per-process memory limit for the worker (the POSIX `resource` limits do not exist there). OCR is therefore
bounded by pixel count, page count, time and a cap on simultaneous workers instead (below).

## Linux

```bash
sudo apt-get install -y tesseract-ocr          # plus tesseract-ocr-deu etc. for other languages
python -m app.services.file_intel.ocr_selftest
```

## Settings (`backend/.env`)

| Setting | Default | Meaning |
|---|---|---|
| `TESSERACT_CMD` | empty | Full path to `tesseract`/`tesseract.exe`; empty = PATH, then standard Windows folders |
| `TESSDATA_PREFIX` | empty | Folder holding `*.traineddata`; normally not needed |
| `OCR_LANGUAGES` | `eng` | e.g. `eng+deu`; each pack must be installed. Validated; anything else refuses to start |
| `OCR_MAX_PAGES` | 50 | Scanned PDF pages / image frames OCR'd per file |
| `OCR_MAX_PIXELS` | 25000000 | Larger pages/images are shrunk before OCR (a tiny PDF can declare a gigantic page) |
| `OCR_PAGE_TIMEOUT_SECONDS` | 20 | One OCR call; a stuck Tesseract is killed |
| `OCR_TIME_BUDGET_SECONDS` | 0 | All OCR in one file; 0 = 60% of `EXTRACT_TIMEOUT_SECONDS` (never above 85%) |
| `EXTRACT_MAX_CONCURRENT` | 0 | Simultaneous extraction workers; 0 = max(2, CPU cores / 2) |
| `EXTRACT_QUEUE_SECONDS` | 20 | Wait for a free worker before the upload answers **HTTP 503** (`Retry-After: 10`) |

## What happens at the limits

OCR stops cleanly and **tells the user**; text already read is kept. A page limit, the time budget, a per-page timeout or a
page that fails produces a warning naming the pages (`meta.ocr_pages_skipped`, `meta.ocr_errors`) and
`meta.ocr_status = "partial"`. The upload fails only when nothing at all could be read, and the message says why (no
readable text, OCR unavailable, language data missing, limit reached before any page was read).

`meta.ocr_status` is one of `ok`, `no_text`, `partial`, `not_needed`, `unavailable`, `language_missing`.

Multi-page TIFFs (and animated GIF/WebP) are OCR'd frame by frame under the same limits. Photos are rotated by their EXIF
orientation before OCR. Line and paragraph breaks from the page are preserved in the stored text.

## Temporary files

The worker's temp directory is its private per-job folder (`TMPDIR`/`TEMP`/`TMP`), which the server deletes even when it has
to kill the worker, so the engine's temporary page images never reach the shared system temp folder.

## Limitations

- OCR confidence is Tesseract's word-confidence aggregate, not a probability that the full page is correct.
- Handwriting recognition is best-effort and may be poor. Pages rotated by 90/180 degrees *in the pixels* (no EXIF) are not
  auto-detected.
- OCR does not visually redact faces, identity documents, signatures or other sensitive pixels.
- If Tesseract/PyMuPDF is unavailable, scanned pages are reported as unreadable rather than fabricated.
- The Windows behaviour described here has been exercised by simulation (see `tests/test_ocr_integration.py`) and by the
  self-test; run the self-test on your machine to confirm it there.
