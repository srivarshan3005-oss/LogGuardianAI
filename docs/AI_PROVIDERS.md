# AI Providers (Universal Chat)

This covers the **streaming chat providers** used by the AI Assistant
(`/assistant`). The older one-shot providers used by incident analysis,
runbooks and comms are documented in [AI_PROVIDER_GUIDE.md](AI_PROVIDER_GUIDE.md)
and are unchanged.

## Supported providers

| Provider | Name in API | Class | Needs | Cost class |
|---|---|---|---|---|
| Ollama | `ollama` | **local** | Ollama installed + a pulled model, `OLLAMA_ENABLED=true` | **1 + 4**: free & open source; requires local hardware |
| Anthropic Claude | `claude` | external | `ANTHROPIC_API_KEY` (or a personal key in Settings) | **3**: paid per use |
| OpenAI | `openai` | external | `OPENAI_API_KEY` (or personal key) | **3**: paid per use |
| Google Gemini | `gemini` | external | `GOOGLE_API_KEY` (or personal key) | **2**: free tier with quotas/rate limits, paid beyond |
| OpenAI-compatible | `openai_compatible` | external, or local if `OPENAI_COMPATIBLE_IS_LOCAL=true` | `OPENAI_COMPATIBLE_BASE_URL` + `_MODEL` (key optional) | depends on the endpoint (a local server is free; hosted services vary — check their current terms) |

Cost classes: 1 = completely free & open source, 2 = free tier with quotas,
3 = paid after trial/quota, 4 = requires local hardware, 5 = optional paid
upgrade. **Nothing here promises unlimited free inference.** Free tiers and
prices are set by the vendors and change; this repo does not track them.

### Dependencies added in Milestone 1

| Package | Where | License | Cost class |
|---|---|---|---|
| `react-markdown`, `remark-gfm`, `rehype-highlight` (+ `highlight.js`, `lowlight`) | frontend | MIT / BSD-3-Clause | 1 |
| `axe-core` | frontend, tests only | MPL-2.0 | 1 |
| `pypdf` (7.2.0), `python-docx`, `openpyxl`, `python-pptx`, `defusedxml`, `Pillow` | backend (Milestone 2) | BSD-3 / MIT / MIT / MIT / PSF / MIT-CMU | 1 |

## Free / local mode (practical setup)

1. Install Ollama from <https://ollama.com> (free, open source).
2. `ollama pull llama3.2` (a ~3B model; ~2 GB download).
3. In `backend/.env`: `OLLAMA_ENABLED=true` (defaults: `OLLAMA_BASE_URL=http://localhost:11434`, `OLLAMA_MODEL=llama3.2`).
4. Restart the backend, open **AI Assistant → Providers → Check all providers**.

**Hardware reality check:** small models (1–3B) run on a laptop CPU with 4–8 GB
free RAM but are slow and noticeably less capable than hosted models; 7–8B
models want ~8–16 GB RAM or a GPU. Answer quality and speed are entirely
determined by the model and your machine.

**Docker:** `docker compose --profile local-ai up -d` starts an `ollama`
service (then `docker compose exec ollama ollama pull llama3.2` and set
`OLLAMA_ENABLED=true`). *This compose profile has not been run in this
repo's test environment (no Docker available there).*

Because Ollama is a **local** provider it keeps working when an organization
disables external AI — no prompt leaves your infrastructure.

## OpenAI-compatible endpoints

Works with any server that implements `POST {base}/chat/completions` with
streaming (LM Studio, vLLM, llama.cpp server, and hosted gateways such as
Groq or OpenRouter).

```
OPENAI_COMPATIBLE_BASE_URL=http://localhost:1234/v1    # include the /v1 prefix
OPENAI_COMPATIBLE_MODEL=your-model-id
OPENAI_COMPATIBLE_API_KEY=                              # only if the server needs one
OPENAI_COMPATIBLE_LABEL=LM Studio                       # shown in the UI
OPENAI_COMPATIBLE_IS_LOCAL=true                         # ONLY if you control the machine
```

The base URL is **server configuration, not user input** — end users cannot
point the server at arbitrary hosts, which is what keeps this from being an
SSRF vector. Mark an endpoint local only if it truly is: that flag lets it
bypass an organization's "no external AI" policy.

## How "Auto" and fallback work

* **Auto** (default): tries providers in `AI_CHAT_PROVIDER_ORDER`
  (default `ollama, claude, openai, gemini, openai_compatible`), skipping any
  that are unconfigured or blocked by governance. If you saved a personal API
  key in Settings, that provider is tried first.
* **Explicit provider**: only that provider is used. If it fails you get its
  error — no silent switch (important for privacy and cost). Tick **"Fall back
  if it fails"** to allow the rest of the Auto order after it.
* Retries and fallback only happen **before the first token**. Once text has
  reached you it can't be un-sent or spliced with another model's output, so a
  mid-stream failure keeps the partial text (marked as interrupted) and shows
  the error.
* Retried: HTTP 429 (honouring `Retry-After`, capped at
  `CHAT_RETRY_AFTER_CAP_SECONDS`=8s; a longer wait skips retries and falls
  over), 5xx, timeouts, dropped connections — `CHAT_MAX_RETRIES` (default 2)
  with exponential backoff. Not retried: bad key, unknown model, bad request.

## Governance (unchanged rules, applied to chat)

Chat goes through the same organization controls as the rest of the AI layer
(see [AI_GOVERNANCE_GUIDE.md](AI_GOVERNANCE_GUIDE.md)):

* External AI disabled → only **local** providers are usable; others are shown
  as unavailable and requests fail with a clear "blocked" message.
* Organization provider allow-list → enforced for every chat provider,
  including local ones (a local provider must be on the list if a list is set).
* **Redaction**: text sent to **external** providers is redacted (secrets,
  tokens, etc., per the existing redactor). Your saved transcript keeps your
  original words. Local providers receive the original text.
* **Audit**: every chat turn (including blocked ones) writes an `audit_log`
  row: task `universal_chat`, provider, model, status, token counts,
  classification tags, redaction names. **Message content is never written to
  the audit log.** Connection tests are audited as `provider_test`.

## Capability metadata

`GET /api/ai/chat/models` returns per-model `streaming`, `vision`, `tools` and
`context_window`. `vision`/`tools`/`context_window` are **`null` = unknown**
unless the provider's own listing supplies them (Gemini supplies the input
token limit). They are never guessed. Streaming is `true` for every provider
because that is what these adapters implement. Image input is wired into all four adapters (OpenAI-style `image_url`, Anthropic `image`, Gemini `inlineData`, Ollama `images`) and verified on mocked transports and over a live fake-Ollama socket; **whether a given model can actually read images is not verified** — `vision` stays `null` (unknown).

## Token usage

Token counts are stored per assistant message **only if the provider reports
them** (otherwise `null`; the UI shows nothing rather than an estimate). The
context-window budget (`CHAT_MAX_CONTEXT_TOKENS`) is a **chars÷4 estimate**,
not a real tokenizer.

## Security notes specific to providers

* Keys are never returned by any endpoint, never logged, and error messages
  are built from fixed strings plus a short, secret-scrubbed, redacted excerpt
  of the provider's own error text (≤200 chars). Raw `httpx` exception text
  (which can contain URLs) is never surfaced.
* Gemini keys are sent in the `x-goog-api-key` **header**, not the URL.
* Personal keys use the existing encrypted `user_ai_settings` storage.

## Not verified against real providers

All adapters are tested against **mocked HTTP transports** that reproduce each
provider's documented streaming format, plus one live end-to-end run against a
local fake Ollama server. They have **not** been run against the real
Anthropic/OpenAI/Gemini/Ollama services (no keys, network or Ollama binary in
the development sandbox). Known risk areas to check first with real keys:
OpenAI model-specific parameter requirements (`max_completion_tokens`
is used for the official OpenAI endpoint), and Gemini "thinking" models that
spend output tokens before emitting text. Use **Providers → Send test
message** to verify each provider on your own setup.

## Multimodal provider notes (Milestone 7)

The universal chat adapters already serialize image parts for OpenAI-compatible, Anthropic, Gemini and Ollama protocols. Milestone 7 adds a conservative model-name allow-list in `app.services.multimodal.vision_capability`; unknown model capabilities are not inferred. Image transmission still requires the existing server opt-in and organization consent gate. STT, server TTS and image generation use authenticated OpenAI REST endpoints only; no silent provider fallback is performed. These actions may be billable and require explicit API calls, organization consent and provider allow-list permission. See `MULTIMODAL_AI.md`.
