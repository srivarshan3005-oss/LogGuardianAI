# File intelligence — Milestone 6

## Pipeline

Uploads continue to use the existing `detect -> isolated worker -> extraction -> attachment record` path. File signatures are validated server-side; stored filenames remain random; original uploads are not modified. The extraction worker receives a minimal environment, runs with resource limits and a wall-clock timeout, and returns bounded JSON.

## Supported extraction

| Format | Method | Current behavior |
|---|---|---|
| PDF | pypdf + optional PyMuPDF/Tesseract + pdfplumber | Embedded text first; OCR only on empty-text pages; page references; digital table extraction |
| PNG/JPEG/GIF/WebP/TIFF | Pillow + optional Tesseract | Metadata inspection and OCR text; original image bytes preserved |
| DOCX/XLSX/PPTX | python-docx/openpyxl/python-pptx | Existing structured extraction |
| DOC/XLS/PPT | LibreOffice headless conversion in temporary worker directory | Converts to DOCX/XLSX/PPTX, then uses existing extractors |
| CSV/text/code/ZIP | Existing parsers and ZIP inspection | Existing behavior retained |

Legacy Office conversion requires LibreOffice installed on the backend host. OCR requires the Tesseract executable and Python packages. PDF OCR rendering requires PyMuPDF. PDF table extraction requires pdfplumber. If a dependency is missing, the worker returns a safe warning or error.

## Tables

PDF table extraction is based on pdfplumber's layout/table heuristics. Extracted tables are stored in attachment metadata with page number, table number, row/cell relationships and a quality caveat. A CSV export endpoint is available for extracted PDF tables. Complex merged cells, multi-page continuation and scanned table reconstruction are not guaranteed; OCR'd scanned table text is not automatically promoted to a reliable cell grid.

## Retrieval

BM25 remains the guaranteed default. An optional local semantic layer is activated only when `LOCAL_EMBEDDING_MODEL_PATH` points to a pre-downloaded SentenceTransformer model and `sentence-transformers` is installed in the backend environment. It never downloads a model or calls an external embedding API automatically. Hybrid ranking uses a configurable similarity threshold. Embeddings are computed on demand and are not persisted; persistent vector indexing, incremental embedding lifecycle and cross-document reranking are not implemented in this milestone.

## Image privacy

The original image upload remains unchanged. OCR output is treated as untrusted extracted text and passes through the existing chat redaction/governance path. EXIF presence is reported, and image pixels are re-encoded to JPEG (removing metadata) before any approved model transmission. This is metadata sanitization only, not visual redaction. Pixel transmission is disabled by default and requires both `IMAGE_EXTERNAL_AI_ENABLED=true` and recorded organization external-AI consent/policy approval. Visual content can still contain faces, IDs, signatures, handwriting and other sensitive data; no visual anonymization is claimed.

## Quality and citations

Attachment metadata includes file type, extraction method, processing duration and a coarse quality state. OCR page references are retained in section markers. Search hits carry source filename, page/sheet/slide labels or line ranges. A truncated or warned extraction must be treated as partial; absence from extracted text is not proof that the source document lacks the information.

## Dependency and cost classification

| Component | License / cost class | Operational requirement |
|---|---|---|
| Tesseract OCR | Free/open source (Apache-2.0) | Separate OS binary and optional language packs; CPU usage grows with pages |
| pytesseract | Free/open source (Apache-2.0) | Python wrapper only; requires Tesseract executable |
| PyMuPDF | Free under AGPL-3.0 or commercial license | Local PDF rasterization; review AGPL obligations before proprietary distribution |
| pdfplumber | Free/open source (MIT) | Local PDF text/table layout extraction |
| LibreOffice | Free/open source (MPL-2.0) | OS package/binary for legacy Office conversion |
| SentenceTransformers (optional) | Free/open source (Apache-2.0) | Optional separately installed package plus pre-downloaded model; local CPU/GPU RAM/storage required; no model auto-download |
| Existing configured AI providers | Provider-dependent | May incur provider usage charges; OCR and BM25 do not require paid AI |

The new Python pins used by this milestone are PyMuPDF 1.26.7, pytesseract 0.3.13 and pdfplumber 0.11.9. They were import-tested at these versions in the development environment. A complete clean virtualenv resolution was blocked by unavailable package-index DNS.
