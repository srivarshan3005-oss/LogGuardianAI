"""Safe project (ZIP) inspection. Runs inside the isolated worker.

Nothing is ever written to disk: entries are read from the archive into memory
with hard byte caps. Dangerous entries (path traversal, absolute paths,
symlinks, encrypted, nested archives) are listed and flagged but never read.
Output is a Markdown project report plus selected file contents, as
⟦file <path>⟧ sections that retrieval can cite by file and line.
"""
from __future__ import annotations

import json
import posixpath
import re
import tomllib
import zipfile
from collections import Counter

from app.ai.governance.redactor import _PATTERNS as SECRET_PATTERNS
from app.services.file_intel.extractors import Extraction, ExtractionError, cap, clean, marker

SKIP_DIRS = {"node_modules", ".git", ".hg", ".svn", "venv", ".venv", "env", "__pycache__", "dist", "build", "target",
             ".idea", ".vscode", ".next", ".nuxt", "coverage", ".pytest_cache", ".mypy_cache", "vendor", "bin", "obj"}
NESTED_ARCHIVES = {".zip", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".7z", ".rar", ".jar", ".war"}
BINARY_EXT = {".exe", ".dll", ".so", ".dylib", ".bin", ".class", ".o", ".a", ".pyc", ".msi", ".apk", ".dmg", ".iso",
              ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".woff", ".woff2", ".ttf", ".otf", ".mp3", ".mp4",
              ".mov", ".avi", ".sqlite", ".db", ".pkl", ".npy", ".parquet"}
LANGS = {".py": "Python", ".java": "Java", ".js": "JavaScript", ".jsx": "JavaScript (JSX)", ".mjs": "JavaScript", ".ts": "TypeScript",
         ".tsx": "TypeScript (TSX)", ".html": "HTML", ".htm": "HTML", ".css": "CSS", ".scss": "SCSS", ".c": "C", ".h": "C/C++ header",
         ".cpp": "C++", ".cc": "C++", ".hpp": "C++", ".cs": "C#", ".go": "Go", ".rs": "Rust", ".php": "PHP", ".rb": "Ruby",
         ".sh": "Shell", ".bat": "Batch", ".ps1": "PowerShell", ".kt": "Kotlin", ".swift": "Swift", ".sql": "SQL", ".vue": "Vue",
         ".svelte": "Svelte", ".dart": "Dart", ".scala": "Scala", ".lua": "Lua", ".r": "R"}
TEXT_EXT = set(LANGS) | {".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".xml", ".properties",
                         ".gradle", ".rst", ".csv", ".tsv", ".lock", ".env", ".gitignore", ".dockerignore", ".editorconfig"}
SENSITIVE_NAMES = {".env", "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", ".npmrc", ".pypirc", ".htpasswd", "credentials",
                   "credentials.json", "secrets.json", "secrets.yml", "secrets.yaml", ".netrc", "kubeconfig"}
SENSITIVE_EXT = {".pem", ".key", ".p12", ".pfx", ".jks", ".keystore", ".kdbx", ".ovpn"}
MARKERS = {
    "package.json": "Node.js", "requirements.txt": "Python (pip)", "pyproject.toml": "Python (pyproject)", "setup.py": "Python (setuptools)",
    "Pipfile": "Python (pipenv)", "pom.xml": "Java (Maven)", "build.gradle": "Java/Kotlin (Gradle)", "build.gradle.kts": "Kotlin (Gradle)",
    "go.mod": "Go modules", "Cargo.toml": "Rust (Cargo)", "composer.json": "PHP (Composer)", "Gemfile": "Ruby (Bundler)",
    "Dockerfile": "Docker", "docker-compose.yml": "Docker Compose", "docker-compose.yaml": "Docker Compose",
    "alembic.ini": "Alembic migrations", "tsconfig.json": "TypeScript", "vite.config.js": "Vite", "vite.config.ts": "Vite",
    "next.config.js": "Next.js", "angular.json": "Angular", "manage.py": "Django project", "Makefile": "Make",
}
FRAMEWORK_DEPS = {
    "react": "React", "vue": "Vue", "svelte": "Svelte", "@angular/core": "Angular", "next": "Next.js", "express": "Express",
    "vite": "Vite", "tailwindcss": "Tailwind CSS", "jest": "Jest", "vitest": "Vitest", "flask": "Flask", "django": "Django",
    "fastapi": "FastAPI", "sqlalchemy": "SQLAlchemy", "pytest": "pytest", "spring-boot-starter-web": "Spring Boot", "spring-boot": "Spring Boot",
    "junit": "JUnit", "gin-gonic/gin": "Gin", "actix-web": "Actix", "tokio": "Tokio", "laravel/framework": "Laravel", "rails": "Rails",
}
PRIORITY_NAMES = ("readme", "package.json", "requirements", "pyproject", "pom.xml", "build.gradle", "dockerfile", "docker-compose",
                  "main.", "app.", "index.", "server.", "manage.py", "settings", "config", ".env.example", "setup.py")


def _safe_name(raw: str) -> tuple[str | None, str | None]:
    """-> (normalized_path, None) or (None, reason)."""
    if "\x00" in raw:
        return None, "NUL byte in name"
    name = raw.replace("\\", "/")
    if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        return None, "absolute path"
    parts = [p for p in name.split("/") if p not in ("", ".")]
    if ".." in parts:
        return None, "path traversal (..)"
    return "/".join(parts), None


def _is_symlink(info: zipfile.ZipInfo) -> bool:
    return (info.external_attr >> 16) & 0o170000 == 0o120000


def _scan_secrets(path: str, text: str, findings: list[dict], limit: int = 60) -> None:
    for kind, pattern in SECRET_PATTERNS:
        for m in pattern.finditer(text):
            if len(findings) >= limit:
                return
            findings.append({"file": path, "line": text.count("\n", 0, m.start()) + 1, "kind": kind})
            if sum(1 for f in findings if f["file"] == path and f["kind"] == kind) >= 5:
                break


def _deps(name: str, text: str) -> list[str]:
    out: list[str] = []
    try:
        if name == "package.json":
            data = json.loads(text)
            for sect in ("dependencies", "devDependencies"):
                out += [f"{k} {v}" for k, v in (data.get(sect) or {}).items()]
        elif name == "requirements.txt":
            out = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith(("#", "-"))]
        elif name == "pyproject.toml":
            data = tomllib.loads(text)
            out += list((data.get("project") or {}).get("dependencies") or [])
            out += [f"{k} {v}" if isinstance(v, str) else k for k, v in ((data.get("tool") or {}).get("poetry") or {}).get("dependencies", {}).items() if k != "python"]
        elif name == "Cargo.toml":
            out = [f"{k} {v}" if isinstance(v, str) else k for k, v in (tomllib.loads(text).get("dependencies") or {}).items()]
        elif name == "go.mod":
            out = [ln.strip().removeprefix("require ").strip() for ln in text.splitlines() if re.match(r"\s*(require\s+)?[\w.\-/]+\.[\w.\-/]+\s+v[\d.]", ln)]
        elif name == "pom.xml":
            from defusedxml import ElementTree as ET
            root = ET.fromstring(text)
            for dep in root.iter():
                if dep.tag.endswith("}dependency") or dep.tag == "dependency":
                    aid = next((c.text for c in dep if c.tag.rsplit("}", 1)[-1] == "artifactId"), None)
                    if aid:
                        out.append(aid.strip())
    except Exception:  # noqa: BLE001 - a malformed manifest just yields no dependency list
        return []
    return out[:200]


def _priority(path: str) -> tuple[int, int]:
    low = posixpath.basename(path).lower()
    rank = 0 if any(low.startswith(p) or low == p for p in PRIORITY_NAMES) else 1
    return rank, path.count("/")


def inspect_zip(path: str, limits: dict) -> Extraction:
    ex = Extraction()
    max_uncompressed = limits["zip_max_uncompressed_mb"] * 1024 * 1024
    try:
        zf = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise ExtractionError("This ZIP archive is corrupted or not a valid ZIP.") from None
    with zf:
        infos = zf.infolist()
        if len(infos) > limits["zip_max_entries"]:
            raise ExtractionError(f"The archive has {len(infos):,} entries (limit {limits['zip_max_entries']:,}); it was rejected.")
        total = sum(i.file_size for i in infos)
        if total > max_uncompressed:
            raise ExtractionError(f"The archive expands to {total / 1048576:.0f} MB (limit {limits['zip_max_uncompressed_mb']} MB); it was rejected as a possible decompression bomb.")
        for i in infos:
            if i.file_size > 1048576 and i.compress_size and i.file_size / i.compress_size > limits["zip_max_ratio"]:
                raise ExtractionError("The archive contains an entry with an extreme compression ratio and was rejected as a possible decompression bomb.")

        skipped: list[dict] = []
        ignored_dirs: Counter = Counter()
        files: list[tuple[str, zipfile.ZipInfo]] = []
        for info in infos:
            if info.is_dir():
                continue
            name, reason = _safe_name(info.filename)
            if reason:
                skipped.append({"entry": clean(info.filename)[:160], "reason": reason})
                continue
            if _is_symlink(info):
                skipped.append({"entry": name, "reason": "symbolic link"})
                continue
            if info.flag_bits & 0x1:
                skipped.append({"entry": name, "reason": "encrypted entry"})
                continue
            ext = posixpath.splitext(name)[1].lower()
            if ext in NESTED_ARCHIVES:
                skipped.append({"entry": name, "reason": "nested archive (not expanded)"})
                continue
            top = next((p for p in name.split("/")[:-1] if p in SKIP_DIRS), None)
            if top:
                ignored_dirs[top] += 1
                continue
            files.append((name, info))

        lang_files: Counter = Counter()
        lang_lines: Counter = Counter()
        frameworks: set[str] = set()
        deps: dict[str, list[str]] = {}
        sensitive: list[str] = []
        binaries: list[str] = []
        secrets: list[dict] = []
        contents: list[tuple[str, str]] = []
        read_budget = limits["max_chars"]
        per_file = limits["zip_max_file_read_kb"] * 1024

        ordered = sorted(files, key=lambda f: _priority(f[0]))
        for name, info in ordered:
            base = posixpath.basename(name)
            ext = posixpath.splitext(name)[1].lower()
            low = base.lower()
            if low in SENSITIVE_NAMES or (low.startswith(".env") and low != ".env.example") or ext in SENSITIVE_EXT:
                sensitive.append(name)
            if ext in BINARY_EXT or ext in {".exe", ".dll", ".so"}:
                binaries.append(name)
            if base in MARKERS:
                frameworks.add(MARKERS[base])
            if ext in LANGS:
                lang_files[LANGS[ext]] += 1
            readable = (ext in TEXT_EXT or base in MARKERS or low in {"dockerfile", "makefile", "readme", "license"}) and ext not in BINARY_EXT
            if not readable or low in {"id_rsa", "id_dsa", "id_ecdsa", "id_ed25519"} or ext in SENSITIVE_EXT:
                continue   # never read private-key files or non-text into the report
            try:
                with zf.open(info) as fh:
                    raw = fh.read(per_file + 1)
            except Exception:  # noqa: BLE001
                skipped.append({"entry": name, "reason": "could not be read"})
                continue
            if b"\x00" in raw[:4096]:
                continue
            text = clean(raw[:per_file].decode("utf-8", errors="replace"))
            if len(raw) > per_file:
                text += f"\n[… file truncated at {limits['zip_max_file_read_kb']} KB …]"
            if ext in LANGS:
                lang_lines[LANGS[ext]] += text.count("\n") + 1
            _scan_secrets(name, text, secrets)
            if base in ("package.json", "requirements.txt", "pyproject.toml", "pom.xml", "go.mod", "Cargo.toml"):
                found = _deps(base, text)
                if found:
                    deps[name] = found
                    blob = " ".join(found).lower()
                    for key, label in FRAMEWORK_DEPS.items():
                        if re.search(rf"(^|[\s\"'/@]){re.escape(key)}([\s\"'=<>~^!,;:]|$)", blob):
                            frameworks.add(label)
            if read_budget > 0 and text.strip():
                contents.append((name, text))
                read_budget -= len(text)

        # Report ------------------------------------------------------------------
        L = ["# Project report", "",
             f"- Archive entries: {len(infos):,} ({len(files):,} analysed files, {sum(ignored_dirs.values()):,} in ignored folders, {len(skipped)} skipped)",
             f"- Uncompressed size: {total / 1024:.0f} KB"]
        if lang_files:
            L += ["", "## Languages (files / lines read)"] + [f"- {k}: {v} / {lang_lines[k]:,}" for k, v in lang_files.most_common(15)]
        if frameworks:
            L += ["", "## Frameworks, tooling and project markers"] + [f"- {f}" for f in sorted(frameworks)]
        if deps:
            L += ["", "## Declared dependencies"]
            for manifest, items in deps.items():
                L.append(f"- {manifest} ({len(items)}): " + ", ".join(items[:40]) + (" …" if len(items) > 40 else ""))
        if sensitive:
            L += ["", "## Sensitive-looking files (flagged, contents NOT read)"] + [f"- {s}" for s in sensitive[:40]]
        if secrets:
            L += ["", "## Possible hard-coded secrets (values are never shown)"] + [f"- {s['file']}:{s['line']} — {s['kind']}" for s in secrets[:40]]
        if binaries:
            L += ["", f"## Binary / non-text files ({len(binaries)}; not read)"] + [f"- {b}" for b in binaries[:25]]
        if ignored_dirs:
            L += ["", "## Ignored folders"] + [f"- {d}/ ({n} files)" for d, n in ignored_dirs.most_common(10)]
        if skipped:
            L += ["", "## Skipped entries"] + [f"- {s['entry']} — {s['reason']}" for s in skipped[:30]]
        tree = [n for n, _ in sorted(files)][:300]
        L += ["", "## File list" + (f" (first 300 of {len(files)})" if len(files) > 300 else "")] + [f"- {t}" for t in tree]
        report = "\n".join(L)

        parts = [f"{marker('project report')}\n{report}"] + [f"{marker('file ' + n)}\n{t}" for n, t in sorted(contents)]
        ex.text = cap("\n\n".join(parts), limits["max_chars"], ex)
        ex.page_count = None
        ex.meta = {
            "entries": len(infos), "files_analysed": len(files), "files_with_text": len(contents),
            "languages": dict(lang_files.most_common(15)), "frameworks": sorted(frameworks),
            "manifests": sorted(deps), "sensitive_files": sensitive[:40], "secret_findings": len(secrets),
            "skipped": skipped[:40], "ignored_folders": dict(ignored_dirs.most_common(10)),
        }
        if secrets:
            ex.warnings.append(f"{len(secrets)} possible hard-coded secret(s) found (see the project report). Values are not displayed.")
        if sensitive:
            ex.warnings.append(f"{len(sensitive)} sensitive-looking file(s) found; their contents were not read.")
        if skipped:
            ex.warnings.append(f"{len(skipped)} unsafe or unreadable archive entries were skipped.")
        if read_budget <= 0:
            ex.truncated = True
            ex.warnings.append("The project is large; not every file's contents are included. Ask about specific files to find them.")
    return ex
