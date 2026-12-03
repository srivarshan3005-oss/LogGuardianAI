# Website Builder

Turns a structured **spec** (site title, theme, pages, sections) into a small, accessible, no-tracking website. Three layers, each usable on its own.

1. **Static template generator** (`POST /api/v1/website-builder/generate`, always available). Deterministic; HTML is escaped; links and markup are validated; ZIP is reproducible.
2. **AI draft** (`POST /api/v1/website-builder/draft`). A model proposes a spec from a short description. It may only emit plain-text spec fields; the output must pass the *same strict
   validation* as a hand-written spec (length limits, slug pattern, allowed themes, no extra keys). One automatic repair attempt feeds the validation errors back to the model;
   if it still fails, **nothing is built** and the errors are shown. The model never writes HTML, CSS, JavaScript or build configuration. Provider choice, consent, allowed-provider policy and credential
   redaction come from the platform's existing AI governance. A valid draft is only loaded into the editable form; nothing is published.
3. **Real framework build** (`POST /api/v1/website-builder/build`, `/build/download`). Vite 8 + React 19 production build, multi-page, content-hashed assets. Pages contain pre-rendered HTML (readable without JavaScript);
   the React layer replaces it on load. Install the pinned toolchain with `.\setup.ps1 -WithSiteBuilder` (or `python scripts/install_site_toolchain.py`; Node 20.19+/22.12+).

## Why a build of AI-influenced content is safe
User/model text is never code. It becomes (a) HTML-escaped markup and (b) `src/site.json`, which Vite imports as data. The JSX, config and HTML skeletons are fixed templates; the only interpolated values are slugs validated as `[a-z0-9-]`.
The build runs in a throw-away directory inside the pinned toolchain tree, with a scrubbed environment, a 120 s timeout, CPU/file-size limits, a V8 heap cap, at most 2 concurrent builds, and (on Linux) inside a fresh network namespace so it cannot reach the network.
The toolchain is installed with `npm ci --ignore-scripts` from a lockfile (0 `npm audit` findings at release). Output is then validated: tag balance, every link/script/stylesheet resolves inside the build, no external resources,
a Content-Security-Policy meta tag, `lang`/title/viewport, exactly one `h1`, a named navigation landmark, `alt` on images. A site that fails validation cannot be downloaded.

## Verified here / not verified
* **PASSED:** real Vite builds; the built JS bundle executed in jsdom renders text identical to the pre-rendered HTML; 10 hostile strings (script tags, template literals, JSON-breaking text, bidi controls, ...) stay inert in both; build directory cleanup
  on success and failure; concurrency cap; network namespace proven to block a loopback connection that succeeds on the host; validator rejects each defect class; API, auth and 503-without-toolchain behaviour; the whole flow in real Firefox. 19 backend tests + 9 page tests.
* **Draft logic PASSED** with a scripted provider (fence/chatter handling, repair, rejection of smuggled keys/slugs, governance). **Real-model draft *quality* is NOT VERIFIED**: the only model available offline was a random-weight protocol-test model, which (correctly) fails validation.
* **Limitation:** opened straight from disk (`file://`) browsers block module scripts, so you see the readable pre-rendered version. Serve the folder over http(s) for the React layer. **Network isolation is Linux-only**; on Windows the build still runs but unisolated (the API response says `network_isolated: false`).
