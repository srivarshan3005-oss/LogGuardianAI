"""Real framework build for the Website Builder: Vite + React, multi-page, with post-build validation.

Safety model
* User/LLM text never becomes code or build configuration. It is (a) HTML-escaped into the pre-rendered markup and
  (b) written to ``src/site.json`` which Vite imports as data. The JS, JSX, config and HTML skeletons are fixed
  templates in this file; the only values interpolated into them are page slugs, which are regex-validated
  (``[a-z0-9-]``) by ``SiteSpec``.
* The build runs ``node vite build`` as a subprocess in a throw-away directory *inside* the pinned toolchain tree
  (so Node resolves react/vite from the toolchain's node_modules with no symlinks), with a scrubbed environment,
  a wall-clock timeout, CPU/file-size rlimits where the OS supports them, a V8 heap cap, capped output, at most
  ``MAX_CONCURRENT_BUILDS`` at a time, and - on Linux where unprivileged namespaces are available - inside a fresh
  *network namespace* so a build step cannot reach the network. Whether network isolation was applied is reported.
* The result is validated before it is offered: tag balance, every link/script/stylesheet resolves inside the
  build, no external resources, CSP present, and basic accessibility structure on every page.
"""
from __future__ import annotations

import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from app.config import settings
from app.services import website_builder as wb
from app.services import winproc

MAX_CONCURRENT_BUILDS = 2
MAX_DIST_BYTES = 3_000_000
MAX_DIST_FILES = 60
BUILD_TIMEOUT_SECONDS = 120
_sem = threading.BoundedSemaphore(MAX_CONCURRENT_BUILDS)
CSP = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'"


class BuildError(Exception):
    def __init__(self, status: int, message: str, detail: str | None = None):
        super().__init__(message)
        self.status, self.message, self.detail = status, message, detail


# ------------------------------------------------------------------ toolchain

def toolchain_dir() -> Path:
    return Path(settings.site_toolchain_dir).resolve()


def toolchain_status() -> dict:
    d = toolchain_dir()
    vite = d / "node_modules" / "vite" / "bin" / "vite.js"
    node = shutil.which("node")
    if not node:
        return {"available": False, "reason": "Node.js (>= 20.19) is not installed."}
    if not vite.is_file() or not (d / "node_modules" / "react" / "package.json").is_file():
        return {"available": False, "reason": "Build toolchain not installed (run: python scripts/install_site_toolchain.py)."}
    try:
        vv = json.loads((d / "node_modules" / "vite" / "package.json").read_text("utf-8"))["version"]
        rv = json.loads((d / "node_modules" / "react" / "package.json").read_text("utf-8"))["version"]
        nv = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return {"available": False, "reason": "Build toolchain is damaged; reinstall it."}
    return {"available": True, "vite": vv, "react": rv, "node": nv, "network_isolation": _netns_available()}


_netns_cache: dict[str, bool] = {}


def _netns_available() -> bool:
    if "v" not in _netns_cache:
        ok = False
        unshare = shutil.which("unshare") if sys.platform.startswith("linux") else None
        if unshare:
            try:
                ok = subprocess.run([unshare, "-Urn", "true"], capture_output=True, timeout=10).returncode == 0
            except (OSError, subprocess.SubprocessError):
                ok = False
        _netns_cache["v"] = ok
    return _netns_cache["v"]


# ------------------------------------------------------------------ project templates (fixed code; no user text)

_MAIN_JSX = """import { createRoot } from 'react-dom/client'
import site from './site.json'
import App from './App.jsx'
import './styles.css'

const root = document.getElementById('root')
const index = Number(document.documentElement.dataset.page || 0)
if (root && site.pages[index]) createRoot(root).render(<App site={site} index={index} />)
"""

_APP_JSX = """const fileFor = (i, slug) => (i === 0 ? 'index.html' : slug + '.html')

function Paragraphs({ body }) {
  return body.split(/\\n\\s*\\n/).map((p) => p.trim()).filter(Boolean).map((p, i) => (
    <p key={i}>{p.split('\\n').flatMap((line, j, a) => (j < a.length - 1 ? [line, <br key={j} />] : [line]))}</p>
  ))
}

export default function App({ site, index }) {
  const page = site.pages[index]
  return (
    <>
      <header>
        <h1>{site.site_title}</h1>
        {site.tagline ? <p>{site.tagline}</p> : null}
        <nav aria-label="Main">
          {site.pages.map((p, i) => (
            <a key={p.slug} href={fileFor(i, p.slug)} aria-current={i === index ? 'page' : undefined}>{p.title}</a>
          ))}
        </nav>
      </header>
      <main>
        <h2>{page.title}</h2>
        {page.sections.map((s, i) => (
          <section key={i}>
            <h2>{s.heading}</h2>
            <Paragraphs body={s.body} />
            {s.bullets.length ? <ul>{s.bullets.map((b, j) => <li key={j}>{b}</li>)}</ul> : null}
          </section>
        ))}
      </main>
      <footer><small>Built with LogGuardianAI Website Builder (Vite + React).</small></footer>
    </>
  )
}
"""


def _vite_config(files: list[str]) -> str:
    inputs = ",\n        ".join("%s: resolve(root, %s)" % (json.dumps(Path(f).stem), json.dumps(f)) for f in files)
    return f"""import {{ defineConfig }} from 'vite'
import react from '@vitejs/plugin-react'
import {{ resolve }} from 'node:path'

const root = import.meta.dirname
export default defineConfig({{
  root,
  base: './',
  plugins: [react()],
  logLevel: 'warn',
  build: {{
    outDir: 'dist', emptyOutDir: true, target: 'es2020', sourcemap: false, assetsInlineLimit: 0,
    rollupOptions: {{ input: {{
        {inputs}
    }} }},
  }},
}})
"""


def _esc(s: str) -> str:
    return wb._esc(s)


def _paras(body: str) -> str:
    """Compact paragraphs (no inter-element whitespace) so the fallback matches React's output exactly."""
    parts = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
    return "".join("<p>%s</p>" % _esc(p).replace("\n", "<br>") for p in parts)


def _body_markup(spec: wb.SiteSpec, idx: int) -> str:
    """Pre-rendered content (no-JS / SEO fallback). Mirrors App.jsx and is replaced by it on load."""
    page = spec.pages[idx]
    nav = "".join('<a href="%s"%s>%s</a>' % (wb._file_for(i, p.slug), ' aria-current="page"' if i == idx else "", _esc(p.title))
                  for i, p in enumerate(spec.pages))
    secs = []
    for s in page.sections:
        ul = ("<ul>" + "".join(f"<li>{_esc(b)}</li>" for b in s.bullets) + "</ul>") if s.bullets else ""
        secs.append(f"<section><h2>{_esc(s.heading)}</h2>{_paras(s.body)}{ul}</section>")
    tag = f"<p>{_esc(spec.tagline)}</p>" if spec.tagline else ""
    return (f'<header><h1>{_esc(spec.site_title)}</h1>{tag}<nav aria-label="Main">{nav}</nav></header>'
            f'<main><h2>{_esc(page.title)}</h2>{"".join(secs)}</main>'
            f'<footer><small>Built with LogGuardianAI Website Builder (Vite + React).</small></footer>')


def _html_entry(spec: wb.SiteSpec, idx: int) -> str:
    page = spec.pages[idx]
    return f"""<!DOCTYPE html>
<html lang="en" data-page="{idx}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta http-equiv="Content-Security-Policy" content="{CSP}">
  <title>{_esc(page.title)} - {_esc(spec.site_title)}</title>
</head>
<body>
  <div id="root">{_body_markup(spec, idx)}</div>
  <script type="module" src="./src/main.jsx"></script>
</body>
</html>
"""


def project_files(spec: wb.SiteSpec) -> dict[str, str]:
    entries = {wb._file_for(i, p.slug): _html_entry(spec, i) for i, p in enumerate(spec.pages)}
    site = spec.model_dump()
    files = dict(entries)
    files.update({
        "src/main.jsx": _MAIN_JSX,
        "src/App.jsx": _APP_JSX,
        "src/styles.css": wb._css(spec.theme),
        # json.dumps escapes quotes/backslashes/control characters; it is imported as DATA by Vite, never evaluated as code.
        "src/site.json": json.dumps(site, ensure_ascii=True, indent=1),
        "vite.config.js": _vite_config(list(entries)),
        "package.json": json.dumps({"name": "site", "private": True, "type": "module"}),
    })
    return files


# ------------------------------------------------------------------ validation of the BUILT output

class _DistChecker(wb._Checker):
    def __init__(self):
        super().__init__()
        self.scripts: list[str] = []
        self.h1 = 0
        self.has_lang = self.has_title_text = self.has_csp = self.has_viewport = False
        self._in_title = False
        self.nav_labelled = True
        self.img_without_alt = 0

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        d = dict(attrs)
        if tag == "script" and d.get("src"):
            self.scripts.append(d["src"])
        if tag == "h1":
            self.h1 += 1
        if tag == "html" and d.get("lang"):
            self.has_lang = True
        if tag == "title":
            self._in_title = True
        if tag == "meta" and (d.get("http-equiv") or "").lower() == "content-security-policy":
            self.has_csp = True
        if tag == "meta" and d.get("name") == "viewport":
            self.has_viewport = True
        if tag == "nav" and not (d.get("aria-label") or d.get("aria-labelledby")):
            self.nav_labelled = False
        if tag == "img" and "alt" not in d:
            self.img_without_alt += 1

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        super().handle_endtag(tag)

    def handle_data(self, data):
        if self._in_title and data.strip():
            self.has_title_text = True


_EXTERNAL = re.compile(r"^(?:[a-z][a-z0-9+.-]*:|//)", re.I)
_CSS_EXTERNAL = re.compile(r"(?:url\(\s*['\"]?\s*(?:https?:)?//|@import\s+(?:url\()?['\"]?\s*(?:https?:)?//)", re.I)


def validate_dist(files: dict[str, bytes]) -> dict:
    problems: list[str] = []
    htmls = sorted(p for p in files if p.endswith(".html"))
    if not htmls:
        problems.append("build produced no HTML pages")
    for path in htmls:
        c = _DistChecker()
        try:
            c.feed(files[path].decode("utf-8"))
            c.close()
        except UnicodeDecodeError:
            problems.append(f"{path}: not valid UTF-8")
            continue
        problems += [f"{path}: {e}" for e in c.errors]
        if c.stack:
            problems.append(f"{path}: unclosed <{c.stack[-1]}>")
        for ref in c.links + c.scripts:
            if _EXTERNAL.match(ref):
                problems.append(f"{path}: external resource not allowed ({ref[:60]})")
                continue
            target = posixpath.normpath(posixpath.join(posixpath.dirname(path), ref.split("#")[0].split("?")[0]))
            if ref.split("#")[0] and target not in files:
                problems.append(f"{path}: broken reference ({ref[:60]})")
        if not c.has_lang: problems.append(f"{path}: <html> has no lang attribute")
        if not c.has_title_text: problems.append(f"{path}: empty <title>")
        if not c.has_csp: problems.append(f"{path}: Content-Security-Policy meta tag missing")
        if not c.has_viewport: problems.append(f"{path}: viewport meta tag missing")
        if c.h1 != 1: problems.append(f"{path}: expected exactly one <h1>, found {c.h1}")
        if not c.nav_labelled: problems.append(f"{path}: <nav> has no accessible name")
        if c.img_without_alt: problems.append(f"{path}: {c.img_without_alt} <img> without alt")
    for path, data in files.items():
        if path.endswith(".css") and _CSS_EXTERNAL.search(data.decode("utf-8", "replace")):
            problems.append(f"{path}: external URL in CSS")
    return {"valid": not problems, "problems": problems,
            "checks": ["html tag balance", "every link/script/stylesheet resolves inside the build", "no external resources (HTML, CSS)",
                       "CSP meta present", "html lang / title / viewport", "exactly one h1 per page", "named navigation landmark",
                       "images have alt"]}


# ------------------------------------------------------------------ the build

def _limits():
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (BUILD_TIMEOUT_SECONDS, BUILD_TIMEOUT_SECONDS))
        resource.setrlimit(resource.RLIMIT_FSIZE, (64 * 1024 * 1024, 64 * 1024 * 1024))
    except Exception:  # pragma: no cover - platform without rlimit
        pass


def build(spec: wb.SiteSpec) -> dict:
    st = toolchain_status()
    if not st["available"]:
        raise BuildError(503, "The Vite build toolchain is unavailable: " + st["reason"])
    if not _sem.acquire(blocking=False):
        raise BuildError(503, "The builder is busy with other builds; retry in a moment.")
    tool = toolchain_dir()
    work = tool / "builds" / uuid.uuid4().hex
    t0 = time.monotonic()
    try:
        for rel, content in project_files(spec).items():
            p = work / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
        node = shutil.which("node")
        cmd = [node, str(tool / "node_modules" / "vite" / "bin" / "vite.js"), "build"]
        isolated = _netns_available()
        if isolated:
            cmd = [shutil.which("unshare"), "-Urn"] + cmd
        env = {"PATH": os.environ.get("PATH", ""), "HOME": str(work), "NODE_ENV": "production", "CI": "1",
               "NODE_OPTIONS": "--max-old-space-size=512", "TMPDIR": str(work), "npm_config_update_notifier": "false"}
        if sys.platform == "win32":
            env["SYSTEMROOT"] = os.environ.get("SYSTEMROOT", "")
            env = winproc.minimal_env(env, temp_dir=work)
            env["USERPROFILE"] = str(work)      # Node/esbuild resolve "home" from USERPROFILE on Windows
        try:
            r = subprocess.run(cmd, cwd=str(work), env=env, capture_output=True, timeout=BUILD_TIMEOUT_SECONDS, check=False,
                               preexec_fn=_limits if os.name == "posix" else None)
        except subprocess.TimeoutExpired:
            raise BuildError(408, "The build timed out.") from None
        if r.returncode != 0:
            tail = (r.stderr or r.stdout or b"").decode("utf-8", "replace")[-1500:]
            raise BuildError(422, "The Vite build failed.", tail)
        dist = work / "dist"
        out: dict[str, bytes] = {}
        total = 0
        for p in sorted(dist.rglob("*")):
            if p.is_symlink():
                raise BuildError(422, "Build output contained a symbolic link; rejected.")
            if p.is_file():
                data = p.read_bytes()
                total += len(data)
                out[p.relative_to(dist).as_posix()] = data
        if not out or len(out) > MAX_DIST_FILES or total > MAX_DIST_BYTES:
            raise BuildError(422, "Build output is empty or exceeds the size/file limits.")
        validation = validate_dist(out)
        return {"files": out, "validation": validation,
                "build": {"tool": "vite", "vite": st["vite"], "react": st["react"], "node": st["node"],
                          "network_isolated": isolated, "duration_ms": int((time.monotonic() - t0) * 1000), "bytes": total}}
    finally:
        shutil.rmtree(work, ignore_errors=True)
        _sem.release()
