# Milestone 2 Report — File & Document Intelligence

Branch: `dev/milestone-2` (from `dev/universal-assistant`, which holds Milestone 1).

## 1. Results (measured)

| Check | End of Milestone 1 | Milestone 2 |
|---|---|---|
| Backend tests | 735 ✓ / 0 ✗ / 1 skip | **833 ✓ / 0 ✗ / 1 skip** (+98 new) |
| Frontend tests | 309 ✓ | **365 ✓** in 39 files (+56 new) |
| Frontend lint / build | 0 / 0 · ✓ | 0 / 0 · ✓ |
| `python -m compileall` | clean | clean |
| Migration chain (empty DB → head → step-down ×2 → head) | ✓ | ✓ (updated test) |
| Live run, real sockets, real worker (`scripts/verify_attachments_live.py`) | — | ✓ |
| Dependency audit of **new** packages | — | clean after fixes below |

The skip is the one pre-existing skipped test. No existing test was weakened or removed;
one M1 UI assertion was updated because the empty-state wording intentionally changed.

**Live run** (real app + fake Ollama that reports what it *received*): a real PDF was
uploaded through the real isolated worker → the model received the page-labelled text,
the untrusted-data note and the question; the stored message held only the question; an
image's pixels arrived in Ollama's `images` field; a hostile ZIP became a safe report
(`../../evil.txt` flagged, never read, nothing written outside the upload dir; files on
disk had random names).

## 2. What was built

**Backend** — `app/services/file_intel/` (`detect`, `extractors`, `zip_inspect`, `worker`,
`extract`, `retrieval`), `routers/attachments.py`, `services/chat_attachments.py`,
`ai/chat/attachment_context.py`, migration `m2b3c4d5e6f7` (`chat_attachments`),
image support in all four provider adapters, honest system-prompt update, runner/audit
extensions, `record_file_event` audit helper. Details: **`docs/FILE_INTELLIGENCE.md`**.

**Frontend** — attach button, drag-and-drop overlay, pasted screenshots, parallel uploads with
progress/abort/removal, file chips on pending and sent messages, a preview dialog showing
exactly what the assistant can read (with warnings, paging, search-inside-file, download),
send-blocking while uploads run, client-side pre-validation.

**Ops** — new env settings, `.env.example`, compose `UPLOAD_DIR` + named volume, Dockerfile
creates the writable upload dir for the non-root user, `backend/data/` git-ignored.

## 3. Problems found and fixed (honest log)

| Found by | Problem | Resolution |
|---|---|---|
| API tests via the real worker | **XLSX uploads failed**: files are stored under random extension-less names (deliberate) and `openpyxl` rejects *paths* with an unknown extension. In-process tests passed only because their fixtures had extensions | open as a file object; regression test runs every parser on extension-less names |
| Weakened-test review | Excel rows were padded with long runs of empty ` \| \| ` cells (wasted context) | trailing empty cells trimmed; test added |
| `pip-audit` | **`pypdf 6.17.0` had 6 advisories** (parser of untrusted PDFs) | upgraded to 7.2.0; audit clean; all PDF tests pass |
| `pip-audit` resolution | my `Pillow==13.0.0.post1` pin exists only in this sandbox, **not on PyPI** — `pip install -r requirements.txt` would have failed for you | pinned to `13.0.0` |
| Test review | a vacuous assertion (`… or True`), a priority-boost test that couldn't fail, and a messy injection assertion | replaced with assertions that can fail |
| Test review | memory-limit test "passed" for the wrong reason (a tiny file fits in 30 MB) | replaced by a child process that applies the worker's limit and tries to allocate 900 MB → `MemoryError` |
| Debugging | extraction failures were invisible to operators (generic user message only) | worker writes the traceback to stderr and the server logs it; users still see only the safe message |
| Integration | the M1 system prompt said the assistant "cannot open files" | prompt, empty-state text and tests updated; the prompt still forbids claiming web/code/system access |
| Process | sandbox PostgreSQL stopped repeatedly (spurious `OperationalError`s) | restart helper; not a code issue |

## 4. Not done / limitations

See `docs/FILE_INTELLIGENCE.md` → *Honest limitations*. In short: **no OCR; no legacy
.doc/.xls/.ppt; no PDF table/layout fidelity; keyword (not semantic) retrieval; images go
unredacted to external providers; the worker is resource-limited process isolation, not a
sandbox (and rlimits are POSIX-only); no virus scanning; not verified in a real browser;
real-provider answer quality (summaries, comparisons, citations, vision) is BLOCKED — only
the pipeline that feeds the model is verified.**

Document *comparison*, *summarisation* and *report generation* are done by the model over the
supplied context — there is no separate comparison engine, and generating downloadable
report files is Milestone 6.

## 5. Still-open items from earlier milestones (unchanged)

Default admin password has no production guard; startup seeding runs in production;
`python-jose`/`ecdsa` and npm `axios`/`follow-redirects` advisories; Gemini key in URL in the
old one-shot adapter; two Alembic constraint-name drifts; tool orchestration not implemented.
(Details: `docs/MILESTONE_1_REPORT.md` §5.)

## 6. Next

Milestone 3 (research / web search) has **not** been started.

## 7. Files changed in Milestone 2 (vs. end of Milestone 1)

**Created** (26)
```
backend/alembic/versions/m2b3c4d5e6f7_add_chat_attachments.py
backend/app/ai/chat/attachment_context.py
backend/app/routers/attachments.py
backend/app/services/chat_attachments.py
backend/app/services/file_intel/__init__.py
backend/app/services/file_intel/detect.py
backend/app/services/file_intel/extract.py
backend/app/services/file_intel/extractors.py
backend/app/services/file_intel/retrieval.py
backend/app/services/file_intel/worker.py
backend/app/services/file_intel/zip_inspect.py
backend/scripts/verify_attachments_live.py
backend/tests/file_fixtures.py
backend/tests/test_attachments_api.py
backend/tests/test_file_intel_extractors.py
backend/tests/test_file_intel_retrieval.py
docs/FILE_INTELLIGENCE.md
docs/MILESTONE_2_REPORT.md
frontend/src/components/assistant/AttachmentChips.jsx
frontend/src/components/assistant/AttachmentPreviewDialog.jsx
frontend/src/components/assistant/__tests__/AttachmentChips.test.jsx
frontend/src/components/assistant/__tests__/AttachmentPreviewDialog.test.jsx
frontend/src/hooks/__tests__/useAttachments.test.jsx
frontend/src/hooks/useAttachments.js
frontend/src/utils/__tests__/attachments.test.js
frontend/src/utils/attachments.js
```

**Modified** (41)
```
.gitignore
README.md
backend/.env.example
backend/Dockerfile
backend/app/ai/chat/context.py
backend/app/ai/chat/prompts.py
backend/app/ai/chat/providers/anthropic_chat.py
backend/app/ai/chat/providers/base.py
backend/app/ai/chat/providers/gemini_chat.py
backend/app/ai/chat/providers/ollama_chat.py
backend/app/ai/chat/providers/openai_style.py
backend/app/ai/chat/runner.py
backend/app/ai/chat/schema.py
backend/app/config.py
backend/app/main.py
backend/app/models.py
backend/app/routers/conversations.py
backend/app/schemas_chat.py
backend/app/services/chat_conversations.py
backend/app/services/security_audit.py
backend/requirements.txt
backend/tests/test_chat_migration.py
docker-compose.yml
docs/ACCEPTANCE_MATRIX.md
docs/AI_PROVIDERS.md
docs/API_CHANGES.md
docs/CHANGELOG.md
docs/CONFIGURATION.md
docs/UNIVERSAL_CHAT.md
frontend/src/components/assistant/Composer.jsx
frontend/src/components/assistant/EmptyChat.jsx
frontend/src/components/assistant/MessageBubble.jsx
frontend/src/components/assistant/__tests__/Composer.test.jsx
frontend/src/components/assistant/__tests__/MessageBubble.test.jsx
frontend/src/hooks/__tests__/useConversationChat.test.jsx
frontend/src/hooks/useConversationChat.js
frontend/src/pages/AssistantPage.jsx
frontend/src/pages/__tests__/AssistantPage.a11y.test.jsx
frontend/src/pages/__tests__/AssistantPage.test.jsx
frontend/src/services/__tests__/chatService.test.js
frontend/src/services/chatService.js
```

**Removed** (0)
```
```

