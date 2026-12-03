# Milestone 3 — Tools and Research (implementation checkpoint)

Date: 2026-11-27

## Scope implemented in this checkpoint

- Added a fixed server-side registry of six read-only tools: `search_incidents`, `get_incident`, `search_logs`, `list_repositories`, `search_knowledge_base`, and `ask_repository`. The repository Q&A tool reuses the existing indexed repository assistant deterministic path and scopes the repository lookup to the authenticated organization.
- Tool handlers scope every query by the authenticated user's `organization_id`; no model-supplied SQL, shell, imports, or arbitrary function names are executed.
- Added authenticated endpoints `GET /api/assistant-tools/catalog` and `POST /api/assistant-tools/{tool_name}/execute`.
- Added SearXNG, Brave Search API, and Tavily search adapters behind one async interface and `POST /api/assistant-tools/web-search`.
- External search is blocked when the existing organization external-AI policy disallows it. Search queries pass through the existing secret redactor. Audit rows contain provider, count, and redaction metadata only, not query or result content.
- Search provider results are size-bounded and non-http(s) result URLs are dropped.

## Important limitations — this is NOT a completed Milestone 3

The following required features are not implemented in this checkpoint and must not be represented as available:

- Tool calls are not yet integrated into the LLM streaming loop; providers do not yet invoke these tools autonomously.
- Per-user allow / ask / deny permissions, persistent permission settings, organization tool policy, approval pause/resume, and approval UI are not implemented.
- Tool activity SSE events and persisted tool-call/result history are not implemented.
- Web page fetching and readable-text extraction are not implemented. Consequently, returned search-provider URLs are not independently fetched or verified page citations; API explicitly labels `citation_status=search_provider_results_not_page_fetched`.
- SSRF-safe page reading, DNS pinning/rebinding protection, redirect validation, robots handling, page cache, quota accounting, multi-query research synthesis, source conflict analysis, and research source cards are not implemented.
- Frontend tool activity, approval and source UI is not implemented.
- Fake model tool-loop, SSRF, hostile-page, citation-integrity, RBAC cross-organization, live-socket and axe acceptance suites remain blocked/not implemented.
- Real provider keys and live search provider behavior have not been tested.

## Verification

- Python `compileall` passed for `backend/app` and `backend/tests/test_m3_tools_registry.py`.
- Added four focused registry/schema unit tests; these were not executed in this environment.
- Focused pytest invocation was attempted but test collection stopped in `tests/conftest.py` because `psycopg2` is not installed (`ModuleNotFoundError`). The three added unit tests were therefore not executed. This is an environment dependency limitation, not a passing test result.
- Frontend dependency installation was attempted online and offline; online access timed out and offline installation failed because `zwitch@2.0.4` was not cached. Frontend tests, lint and production build were therefore not run.
- PostgreSQL is not available in this execution environment. Migration tests, full backend integration tests and live scripts were not run.
- `pip install -r backend/requirements.txt` was attempted but package-index DNS/network access failed. No dependency pins were changed to hide this environment limitation.
- Dependency vulnerability audits and fresh-environment pin resolution were not run.

## Acceptance matrix

| Requirement | Status | Evidence / remaining work |
|---|---|---|
| Fixed read-only tool registry | PASS | Six fixed tools with bounded schemas, including scoped repository Q&A |
| Organization-scoped read handlers | BLOCKED | Organization filters are present in code; DB-backed RBAC and cross-organization isolation tests could not run |
| Authenticated tool catalog and execution API | BLOCKED | Router uses `get_current_user_obj`; API authorization tests could not run |
| Search provider abstraction | BLOCKED | SearXNG, Brave and Tavily adapters are implemented; provider mock/integration tests could not run |
| External search governance and query redaction | BLOCKED | Existing consent and redactor are called; endpoint-level tests could not run |
| Metadata-only audit | BLOCKED | Audit payload is metadata-only in code; DB-backed audit assertions could not run |
| Tool loop integrated with model streaming | NOT IMPLEMENTED | No provider function-calling loop yet |
| Per-user permissions and approval pause/resume | NOT IMPLEMENTED | Requires persistence, SSE and UI |
| Read tools RBAC regression tests | BLOCKED | Requires installed backend dependencies and PostgreSQL test DB |
| SSRF-safe page fetch and DNS pinning | NOT IMPLEMENTED | No page fetch endpoint is exposed |
| Research citations from fetched pages | NOT IMPLEMENTED | Search results are labelled as not page-fetched |
| Frontend activity/approval/source UI | NOT IMPLEMENTED | No frontend integration in this checkpoint |
| Full backend/frontend/migration/live verification | BLOCKED | Dependencies, PostgreSQL and browser runtime not available here |
| Real provider verification | BLOCKED | Requires user-configured provider credentials |

## Configuration

Set one of `SEARXNG_BASE_URL`, `BRAVE_SEARCH_API_KEY`, or `TAVILY_API_KEY`. SearXNG is self-hosted/free/open source; hosted search APIs have provider-specific quotas and pricing that must be checked at deployment time. Search is not considered configured unless a provider is configured and returns successfully.

## Security notes

Search provider results are untrusted data. This checkpoint does not pass raw HTML to a model and does not fetch arbitrary result URLs. Do not describe the current search endpoint as a full research workflow or cite its results as independently verified page contents.


---

# Update 2 — Research security core (implemented AND executed)

Milestone 3 is **still not complete**. This update adds the stdlib-only security core of web research. All of it is
unit-tested against real loopback sockets; none of it is yet wired into an endpoint, tool, or the chat loop.

## Added (backend/app/services/research/)
- `url_guard.py` — scheme allow-list (http/https), port allow-list (80/443), credential/control-char/length rejection,
  IDNA normalisation, public-IP classification (loopback, RFC1918, link-local, CGNAT, multicast, reserved, documentation,
  Teredo, 6to4/NAT64/IPv4-mapped unwrapping, AWS metadata v4/v6), strict "every DNS answer must be public" resolution.
- `safe_fetch.py` — DNS-pinned fetcher (connects to the validated literal IP; TLS SNI/cert verification stays on the hostname),
  per-hop revalidation, redirect cap + loop detection, connect/read/total timeouts, streaming size cap, content-type allow-list,
  bounded gzip/deflate decompression, no cookies/Authorization, robots.txt (fetched through the same guard).
- `extract.py` — stdlib readable-text extraction (drops script/style/hidden/comments/forms; publication date only if present).
- `content_boundary.py` — neutralisation of fake roles/tokens/tool syntax + JSON envelope + per-call random nonce boundary.
- `citations.py` — per-turn registry; rejects fabricated ids, failed fetches, other-turn ids and unfetched URLs.
- `loop_guard.py` — step/time/token/result-size/page budgets, duplicate-call (not re-executed) and repeated-tool loop stop.

## Tests
`tests/test_m3_research_core.py` — **30 tests, 30 passed** (`cd backend; PYTHONPATH=. python3 -m unittest tests.test_m3_research_core`).

## Bugs found by these tests and fixed
1. Slow-drip responses defeated the total timeout (`resp.read(n)` blocks until n bytes). Fixed with `read1`.
2. `http.client` drops the socket on `Connection: close`, breaking per-read deadlines. Fixed by keeping our own socket handle.
3. Boundary builder used a bare `assert` that would crash on a nonce collision; now degrades safely.

## Updated acceptance matrix (supersedes the earlier one where they differ)
| Requirement | Status | Note |
|---|---|---|
| SSRF guard + DNS pinning + redirect validation (module) | PASS | 30-test suite, real sockets |
| Readable-text extraction (module) | PASS | |
| Prompt-injection boundary (module) | PASS | Not yet used by any tool |
| Citation registry (module) | PASS | Not yet used by any endpoint |
| Loop/budget guard (module) | PASS | Not yet used by any loop |
| `fetch_page` tool / endpoint | NOT IMPLEMENTED | Needs registry wiring + asyncio.to_thread |
| Search cache, quota tracking, provider validation | NOT IMPLEMENTED | |
| Multi-query research workflow | NOT IMPLEMENTED | |
| Model tool loop, native function calling, JSON fallback | NOT IMPLEMENTED | |
| Per-user permissions, org policy, approvals, SSE tool events, persistence, migrations | NOT IMPLEMENTED | |
| Frontend tool/approval/source UI, axe tests | NOT IMPLEMENTED | |
| Backend full suite, RBAC/org-isolation tests, migrations, live script | BLOCKED | No pip network, no PostgreSQL. Run: `pip install -r requirements.txt -r requirements-dev.txt && pytest` |
| Frontend tests, lint, build, axe | BLOCKED | No npm network. Run: `cd frontend && npm ci && npm test && npm run lint && npm run build` |
| pip-audit / npm audit | BLOCKED | Needs network |
| Real TLS-to-public-host fetch | BLOCKED | Sandbox has no outbound internet; HTTPS path is code-reviewed only |
