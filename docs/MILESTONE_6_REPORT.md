# Milestone 6 implementation report

## Baseline findings

The supplied Milestone 5 archive contained an isolated extraction worker, PDF/DOCX/XLSX/PPTX/CSV/image/ZIP extractors, BM25 retrieval, authenticated attachment APIs and audit logging. Its PDF extractor explicitly reported that OCR was not implemented; legacy `.doc/.xls/.ppt` files were rejected; image OCR and PDF table extraction were absent; raw image pixels were attached to model requests without a dedicated image-transmission opt-in.

A dedicated Git branch `milestone-6-document-intelligence` and a baseline Git checkpoint were created from the supplied archive.

## Implemented in this source tree

- Tesseract OCR for images and scanned PDF pages, with page markers and available confidence metadata.
- OCR only runs for PDF pages that have no embedded text.
- PDF table extraction using pdfplumber, structured row/cell metadata, page/table labels and CSV export.
- Legacy DOC/XLS/PPT signature detection and LibreOffice headless conversion inside the extraction worker's temporary directory.
- TIFF/TIFF file recognition.
- Extraction method, duration, quality and OCR/table metadata.
- Optional on-demand local SentenceTransformer hybrid retrieval; BM25 remains default.
- Server-side cross-attachment search within an owned conversation.
- Image pixels disabled by default for AI transmission; explicit server opt-in plus organization external-AI consent required; transmitted images are re-encoded to remove EXIF metadata.
- Frontend support for TIFF and legacy Office upload, OCR/table preview, CSV export and conversation-wide attachment search.
- Documentation and real-file tests.

## Verification executed

- `python -m compileall -q backend/app`: PASS.
- Focused extractor/retrieval/M6 tests run with `pytest --noconftest`: 62 passed, 1 warning.
- New M6 real-file tests: 11 passed (PNG OCR, scanned PDF OCR, generated PDF table, LibreOffice DOC/XLS/PPT conversion, invalid OLE rejection, semantic threshold test, image governance gate, EXIF-stripping normalization, TIFF signature detection).
- Existing extractor and retrieval tests: included in the 62 passing tests.
- Real isolated worker OCR and legacy Office conversion: PASS, including DOC/XLS/PPT conversion. Full HTTP upload/search/CSV-export path: BLOCKED because `psycopg2` is missing and PostgreSQL is unavailable.
- Full backend suite: BLOCKED at `tests/conftest.py` import because `psycopg2` is absent; its test fixture also requires PostgreSQL at `localhost:5432/logguardian_test`.
- `pip install psycopg2-binary==2.9.12`: BLOCKED by package-index DNS resolution failure (`Temporary failure in name resolution`).
- Frontend `npm ci`: BLOCKED after timeout; Node v22.16.0 also emits engine incompatibility warnings because locked jsdom requires Node ^22.22.2 or newer and undici requires >=22.19.0.
- `pip-audit`: BLOCKED because the executable is not installed. `npm audit`: not run because dependency installation did not complete.

## Limitations / not implemented

- Persistent vector database/index, incremental embedding persistence/deletion lifecycle: NOT IMPLEMENTED. Semantic retrieval is optional, local, on-demand only.
- Reranking model: NOT IMPLEMENTED.
- Reliable OCR table-cell reconstruction for scanned PDFs: NOT IMPLEMENTED.
- Robust multi-page table continuation and merged-cell reconstruction: NOT IMPLEMENTED; pdfplumber heuristics may return imperfect rows.
- Vision-model chart/diagram interpretation and local-only multimodal routing: NOT IMPLEMENTED.
- Image visual redaction (faces, ID fields, signatures, handwritten personal details): NOT IMPLEMENTED.
- Full document comparison workflow and citation-aware cross-document conflict reconciliation: NOT IMPLEMENTED; users can ask the existing assistant to compare attachments, and conversation-wide search is available.
- Frontend Vitest/lint/build/axe, full backend regression suite, PostgreSQL migration/live HTTP integration and dependency audit: BLOCKED by missing environment dependencies/services (see acceptance matrix).
