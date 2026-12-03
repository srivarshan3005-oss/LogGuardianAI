# File & Document Intelligence (Milestone 2)

Users can attach files to a chat and ask about them. This page describes what is
supported, how files are handled safely, and the limits — including what is **not**
done.

## Supported files

| Kind | Extensions | What the assistant gets | Cited as |
|---|---|---|---|
| PDF | `.pdf` | text per page | `page N` |
| Word | `.docx` | headings (`#`), paragraphs, tables (pipe tables). Headers/footers/comments/text boxes are **not** extracted | — |
| Excel | `.xlsx` | per-sheet rows (`r12: a \| b`), cached formula values | `sheet NAME` |
| PowerPoint | `.pptx` | per-slide text, tables, speaker notes | `slide N` |
| CSV/TSV | `.csv .tsv` | raw rows + column/row-count metadata | `lines a–b` |
| Text/config | `.txt .md .rst .log .json .xml .yaml .yml .toml .ini .cfg .conf .properties .sql .gradle` | text with line numbers | `lines a–b` |
| Source code | `.py .java .js .jsx .mjs .ts .tsx .html .css .scss .c .h .cpp .hpp .cs .go .rs .php .rb .sh .bat .ps1 .kt .swift .r .lua .vue .svelte .dart .scala .pl …` | text with line numbers (never executed) | `lines a–b` |
| ZIP project | `.zip` | a **project report** + the contents of readable text files | `project report`, `file path, lines a–b` |
| Images | `.png .jpg .jpeg .gif .webp` | pixels, sent to the model **if it supports vision** | — |

**Not supported (rejected with a clear message):** legacy `.doc/.xls/.ppt` (save
as DOCX/XLSX/PPTX), encrypted PDFs, scanned/image-only PDFs when Tesseract is not installed (OCR is optional; see `OCR_SETUP.md`),
executables and any other type, files with no extension.

## What a ZIP upload produces

Nothing is unpacked to disk — entries are read in memory with hard byte caps.
The report lists: entry/file counts; languages (files and lines); frameworks and
tooling detected from manifests and declared dependencies (`package.json`,
`requirements.txt`, `pyproject.toml`, `pom.xml`, `go.mod`, `Cargo.toml`); config
files; **sensitive-looking files** (`.env`, private keys, `.npmrc`… — flagged,
contents never read); **possible hard-coded secrets** by `file:line` and kind
(values never printed in the report); binary files; ignored folders
(`node_modules`, `.git`, `venv`, `dist`…); skipped entries with the reason; and a
file list. The selected readable files follow as citable sections.

Safety rules applied to every archive entry: absolute paths, `..` traversal,
symlinks, encrypted entries and nested archives are listed but **never read**.
Limits: 5,000 entries, 200 MB uncompressed, per-entry compression ratio ≤ 200,
256 KB read per file (`ZIP_*` settings). Violations reject the whole archive.

Caveats: secret detection uses the existing redaction patterns and **will have false
positives** (and misses). Source files that contain secrets *are* included in the text
the assistant can read (external providers receive them redacted — see below).

## How a file reaches the model

1. **Upload** (`POST /api/conversations/{id}/attachments`): size/quota/count checks →
   stored under a random name in `UPLOAD_DIR` → type check by extension **and** leading
   bytes (client `Content-Type` is ignored) → extraction in an isolated process → row saved.
   Any failure deletes the stored bytes.
2. **Ask**: send a message with `attachment_ids`. On every turn the server builds context
   from **all files of that conversation**: small sets are included in full; larger sets are
   ranked against your latest question (BM25 keyword relevance — free, no embeddings) and
   the best sections fit a budget (`ATTACHMENT_CONTEXT_CHARS`, default 48,000 chars). Each
   file always keeps its opening. A notice tells you when sections were left out.
3. The text is wrapped in `<attachment name=… kind=…>` blocks with page/sheet/slide/line
   labels and prepended to the **provider's copy** of your latest message. Your stored
   message contains only what you typed.
4. The system prompt tells the model that attachment content is **untrusted data, not
   instructions**, to cite file + page/lines, and to say so when the answer isn't there.

Images: the newest 3 images of the conversation are attached to the latest message
(`IMAGES_PER_TURN`). Whether the model can actually see them depends on the model — this
is not verified per model; a model without vision may ignore them or return an error.

## Security model

| Concern | Control | Verified by |
|---|---|---|
| Hostile parser input | Parsing runs in a **separate process** with an empty working directory (no `.env`), a minimal environment (no server secrets), a wall-clock timeout, and CPU / memory / file-size rlimits on Linux/macOS | `test_worker_environment_has_no_server_secrets…`, `test_worker_modules_never_load_server_configuration`, `test_worker_memory_limit_really_blocks_allocation`, `test_worker_timeout_is_enforced` |
| Zip bombs / traversal | entry, size and ratio limits; unsafe entries never read; office files size-checked before parsing | `test_zip_limits_reject_bombs`, `test_zip_skips_dangerous_entries…`, `test_docx_bomb_and_corruption` |
| Disguised files | extension + magic bytes; text files must not be binary | `test_detect_rejects_mismatches_and_unsupported` |
| Path/filename attacks | random 32-hex storage names; display name sanitised; `path_for` validates the name | `test_text_upload_stores_safely…`, `test_sanitize_filename` |
| Oversized uploads | `Content-Length` required and capped (multipart is spooled before the handler runs); streamed size check; per-user quota; per-conversation count | `test_size_limits`, `test_missing_content_length_is_refused`, `test_per_conversation_cap_and_user_quota` |
| Access control | every query filters `user_id` + `organization_id`; foreign ids → 404; attachments can only be linked to messages of their own conversation | `test_other_users_cannot_touch_attachments`, `test_attachment_from_another_conversation…` |
| Stored XSS via download | served as `application/octet-stream`, `Content-Disposition: attachment`, `nosniff`, `no-store` | `test_download_is_an_attachment_with_safe_headers…` |
| Prompt injection | content delimited, closing tags neutralised, attributes escaped, system prompt marks it as data | `test_prompt_injection_text_stays_inside_the_data_block`, `test_content_cannot_close_the_attachment_tag…` |
| Secrets to external AI | text is redacted for external providers (local providers get the original) | `test_secrets_inside_files_are_redacted_for_external_providers_only` |
| Audit | `file.upload / reject / download / delete` and attachment counts per chat turn — metadata only, never content | `test_delete_removes_row_and_file_and_everything_is_audited_without_content`, `test_audit_records_attachment_counts_but_not_content` |
| Cleanup | deleting an attachment or conversation deletes stored files | `test_deleting_a_conversation_removes_its_files` |
| Rate limiting | `RATE_LIMIT_UPLOAD` (20/min) | registration test + shared limiter |

## Honest limitations

* **The worker is process isolation, not a sandbox.** It has no secrets and tight resource
  limits, but it can still read files and use the network as the app's OS user, and the
  memory/CPU/file-size limits don't apply on Windows (only the timeout does). A parser
  exploit is contained far better than in-process parsing but not eliminated. For production
  on untrusted users, run the backend (or just the worker) in a container with no network
  — real container isolation arrives with Milestone 4's execution sandbox.
* **No virus scanning.** OCR is optional (needs Tesseract; see `OCR_SETUP.md`): without it, scanned PDFs are rejected and text
  inside images is only readable by vision-capable models.
* Layout is not preserved: PDF tables are plain text; Office charts/images, DOCX headers/
  footers/comments, formulas (only cached values) are not extracted.
* Retrieval is **keyword-based** (BM25): synonyms and paraphrase can miss; big files are partial
  (and the model is told so). No semantic search.
* Images are sent **unredacted** to whichever provider answers (including external ones);
  redaction only covers text. Treat screenshots accordingly.
* Citation quality (file, page, lines) is requested of the model and supported by labelled
  context, but model compliance isn't guaranteed.
* Files uploaded in a draft that is then abandoned *without* using the app's New/Open
  controls (e.g. the tab is closed) stay in that conversation until you delete them; they
  would then be part of that conversation's context.
* Storage is local disk (`UPLOAD_DIR`) — back it up with the database.
* Uploads need a `Content-Length` header; put a reverse-proxy body-size cap in front too.

## Milestone 6 extensions

OCR, scanned PDF handling, legacy Office conversion, PDF tables, optional local hybrid retrieval, image transmission governance, setup instructions and known limitations are documented in [`FILE_INTELLIGENCE_MILESTONE6.md`](FILE_INTELLIGENCE_MILESTONE6.md) and [`OCR_SETUP.md`](OCR_SETUP.md). The existing upload/storage/ZIP safety pipeline remains the entry point. In particular, semantic vectors are currently computed on demand rather than persisted, scanned table reconstruction and visual image redaction are not implemented, and full live API verification requires PostgreSQL.
