"""
Read-only GitHub integration (Phase 2 — Code Intelligence & Repository
Understanding). No write access: this module only fetches repo metadata,
file trees, and file content via GitHub's public REST API. No OAuth flow —
public repositories only. A `GITHUB_TOKEN` (personal access token, read-only
scope) can optionally be set to raise the unauthenticated rate limit
(60 req/hr -> 5000 req/hr) and access private repos the token has read
access to; it is never required for public repos.
"""
from __future__ import annotations

import base64

import httpx

from app.config import settings

GITHUB_API_BASE = "https://api.github.com"

# Text file extensions worth indexing content for for. Binary/large files
# are tracked (path, size, sha) but not content-indexed.
TEXT_EXTENSIONS = {
    ".py", ".js", ".jsx", ".ts", ".tsx", ".java", ".go", ".rs", ".rb", ".php",
    ".c", ".cpp", ".h", ".hpp", ".cs", ".swift", ".kt", ".scala", ".sh",
    ".yml", ".yaml", ".json", ".toml", ".ini", ".cfg", ".md", ".txt",
    ".html", ".css", ".sql", ".dockerfile", "Dockerfile",
}
MAX_FILE_CONTENT_BYTES = 200_000  # skip content-indexing anything larger
MAX_FILES_PER_SYNC = 500          # bound sync cost/time for very large repos


def _headers() -> dict:
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if settings.github_token:
        headers["Authorization"] = f"Bearer {settings.github_token}"
    return headers


class GitHubError(Exception):
    """Raised for any GitHub API failure (not found, rate limited, network error)."""


async def fetch_repo_metadata(owner: str, name: str) -> dict:
    url = f"{GITHUB_API_BASE}/repos/{owner}/{name}"
    async with httpx.AsyncClient(timeout=15) as client:
        try:
            resp = await client.get(url, headers=_headers())
        except httpx.HTTPError as exc:
            raise GitHubError(f"Network error reaching GitHub: {exc}") from exc
    if resp.status_code == 404:
        raise GitHubError(f"Repository {owner}/{name} not found (or private and inaccessible).")
    if resp.status_code == 403:
        raise GitHubError("GitHub API rate limit exceeded — set GITHUB_TOKEN to raise the limit.")
    if resp.status_code != 200:
        raise GitHubError(f"GitHub API returned {resp.status_code} for {owner}/{name}.")
    return resp.json()


async def fetch_file_tree(owner: str, name: str, branch: str) -> list[dict]:
    """Returns the full recursive file tree (path, sha, size, type) for a branch."""
    url = f"{GITHUB_API_BASE}/repos/{owner}/{name}/git/trees/{branch}?recursive=1"
    async with httpx.AsyncClient(timeout=30) as client:
        try:
            resp = await client.get(url, headers=_headers())
        except httpx.HTTPError as exc:
            raise GitHubError(f"Network error fetching file tree: {exc}") from exc
    if resp.status_code != 200:
        raise GitHubError(f"GitHub API returned {resp.status_code} fetching the file tree.")
    data = resp.json()
    if data.get("truncated"):
        # GitHub caps tree responses at ~100k entries — extremely large repos
        # get a partial index rather than a hard failure.
        pass
    return [item for item in data.get("tree", []) if item.get("type") == "blob"]


def is_text_file(path: str) -> bool:
    lower = path.lower()
    return any(lower.endswith(ext) or lower == ext.lower() for ext in TEXT_EXTENSIONS)


def detect_language(path: str) -> str:
    ext_to_lang = {
        ".py": "Python", ".js": "JavaScript", ".jsx": "JavaScript", ".ts": "TypeScript",
        ".tsx": "TypeScript", ".java": "Java", ".go": "Go", ".rs": "Rust", ".rb": "Ruby",
        ".php": "PHP", ".c": "C", ".cpp": "C++", ".h": "C", ".hpp": "C++", ".cs": "C#",
        ".swift": "Swift", ".kt": "Kotlin", ".scala": "Scala", ".sh": "Shell",
        ".yml": "YAML", ".yaml": "YAML", ".json": "JSON", ".md": "Markdown",
        ".html": "HTML", ".css": "CSS", ".sql": "SQL",
    }
    for ext, lang in ext_to_lang.items():
        if path.lower().endswith(ext):
            return lang
    return ""


MAX_COMMITS_PER_FILE = 30   # bound per-file history fetch cost
MAX_FILES_PER_COMMIT_SYNC = 60  # bound bulk hotspot/contributor sync cost


async def fetch_file_commits(owner: str, name: str, path: str, branch: str,
                              per_page: int = MAX_COMMITS_PER_FILE) -> list[dict]:
    """
    Returns commit history for a single file path, most recent first, via
    GitHub's `GET /repos/{owner}/{repo}/commits?path=...` endpoint. Each item
    is `{sha, author_name, author_email, message, committed_at}`.
    """
    url = f"{GITHUB_API_BASE}/repos/{owner}/{name}/commits"
    params = {"path": path, "sha": branch, "per_page": per_page}
    async with httpx.AsyncClient(timeout=20) as client:
        try:
            resp = await client.get(url, headers=_headers(), params=params)
        except httpx.HTTPError as exc:
            raise GitHubError(f"Network error fetching commit history: {exc}") from exc
    if resp.status_code == 409:
        return []  # empty repository — no commits yet
    if resp.status_code == 403:
        raise GitHubError("GitHub API rate limit exceeded — set GITHUB_TOKEN to raise the limit.")
    if resp.status_code != 200:
        raise GitHubError(f"GitHub API returned {resp.status_code} fetching commit history for {path}.")

    out = []
    for item in resp.json():
        commit = item.get("commit", {})
        author = commit.get("author", {}) or {}
        gh_author = item.get("author") or {}
        out.append({
            "sha": item.get("sha", ""),
            "author_name": author.get("name") or gh_author.get("login") or "unknown",
            "author_email": author.get("email") or "",
            "message": (commit.get("message") or "").split("\n")[0][:500],
            "committed_at": author.get("date"),
        })
    return out


async def fetch_file_content(owner: str, name: str, sha: str) -> str | None:
    """Fetches and decodes a blob's content by SHA. Returns None if the blob
    isn't valid UTF-8 text (binary file) or fetch fails."""
    url = f"{GITHUB_API_BASE}/repos/{owner}/{name}/git/blobs/{sha}"
    async with httpx.AsyncClient(timeout=15) as client:
        try:
            resp = await client.get(url, headers=_headers())
        except httpx.HTTPError:
            return None
    if resp.status_code != 200:
        return None
    data = resp.json()
    if data.get("encoding") != "base64":
        return None
    try:
        raw = base64.b64decode(data["content"])
        return raw.decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return None


MAX_DIFF_FILES = 300  # bound compare-endpoint file list processing cost


async def fetch_compare(owner: str, name: str, base: str, head: str) -> dict:
    """
    Diffs two refs (branch name, tag, or commit SHA — anything GitHub's
    compare endpoint accepts for either side) via
    `GET /repos/{owner}/{repo}/compare/{base}...{head}`. GitHub computes the
    file-level diff (status, +/- counts, unified patch) itself, so this is
    reused directly rather than re-implemented — see
    app/services/repository_diff.py for what's built on top of it.
    """
    url = f"{GITHUB_API_BASE}/repos/{owner}/{name}/compare/{base}...{head}"
    async with httpx.AsyncClient(timeout=30) as client:
        try:
            resp = await client.get(url, headers=_headers())
        except httpx.HTTPError as exc:
            raise GitHubError(f"Network error comparing {base}...{head}: {exc}") from exc
    if resp.status_code == 404:
        raise GitHubError(f"Could not compare {base}...{head} — one of the refs was not found.")
    if resp.status_code == 403:
        raise GitHubError("GitHub API rate limit exceeded — set GITHUB_TOKEN to raise the limit.")
    if resp.status_code != 200:
        raise GitHubError(f"GitHub API returned {resp.status_code} comparing {base}...{head}.")
    data = resp.json()
    files = data.get("files") or []
    return {
        "status": data.get("status", "unknown"),  # ahead | behind | identical | diverged
        "ahead_by": data.get("ahead_by", 0),
        "behind_by": data.get("behind_by", 0),
        "total_commits": data.get("total_commits", 0),
        "base_commit_sha": (data.get("base_commit") or {}).get("sha", base),
        "merge_base_commit_sha": (data.get("merge_base_commit") or {}).get("sha", ""),
        "files": [
            {
                "path": f.get("filename", ""),
                "previous_path": f.get("previous_filename"),
                "status": f.get("status", "modified"),  # added|removed|modified|renamed|copied|changed|unchanged
                "additions": f.get("additions", 0),
                "deletions": f.get("deletions", 0),
                "changes": f.get("changes", 0),
                "patch": f.get("patch"),
            }
            for f in files[:MAX_DIFF_FILES]
        ],
        "truncated": len(files) > MAX_DIFF_FILES,
    }


async def fetch_file_content_at_ref(owner: str, name: str, path: str, ref: str) -> str | None:
    """
    Fetches one file's text content at a specific ref (branch, tag, or
    commit SHA) via the Contents API — used by the diff engine to read the
    "before"/"after" version of a changed file without walking the full
    tree. Returns None for binary content, missing files, or any fetch
    failure (never raises — a missing side of a diff is a normal outcome
    for added/removed files).
    """
    url = f"{GITHUB_API_BASE}/repos/{owner}/{name}/contents/{path}"
    async with httpx.AsyncClient(timeout=15) as client:
        try:
            resp = await client.get(url, headers=_headers(), params={"ref": ref})
        except httpx.HTTPError:
            return None
    if resp.status_code != 200:
        return None
    data = resp.json()
    if not isinstance(data, dict) or data.get("encoding") != "base64":
        return None
    try:
        raw = base64.b64decode(data["content"])
        return raw.decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return None


async def fetch_branches(owner: str, name: str, per_page: int = 50) -> list[dict]:
    """Lists branches — powers the diff engine's branch-selector UI."""
    url = f"{GITHUB_API_BASE}/repos/{owner}/{name}/branches"
    async with httpx.AsyncClient(timeout=15) as client:
        try:
            resp = await client.get(url, headers=_headers(), params={"per_page": per_page})
        except httpx.HTTPError as exc:
            raise GitHubError(f"Network error listing branches: {exc}") from exc
    if resp.status_code != 200:
        raise GitHubError(f"GitHub API returned {resp.status_code} listing branches.")
    return [{"name": b["name"], "sha": (b.get("commit") or {}).get("sha", "")} for b in resp.json()]


async def fetch_recent_commits(owner: str, name: str, branch: str, per_page: int = 20) -> list[dict]:
    """Lists recent commits on a branch — powers the diff engine's commit-selector UI."""
    url = f"{GITHUB_API_BASE}/repos/{owner}/{name}/commits"
    async with httpx.AsyncClient(timeout=15) as client:
        try:
            resp = await client.get(url, headers=_headers(), params={"sha": branch, "per_page": per_page})
        except httpx.HTTPError as exc:
            raise GitHubError(f"Network error listing commits: {exc}") from exc
    if resp.status_code == 404:
        raise GitHubError(f"Branch '{branch}' was not found.")
    if resp.status_code != 200:
        raise GitHubError(f"GitHub API returned {resp.status_code} listing commits for {branch}.")
    out = []
    for c in resp.json():
        commit = c.get("commit") or {}
        author = commit.get("author") or {}
        out.append({
            "sha": c.get("sha", ""),
            "message": (commit.get("message") or "").split("\n")[0][:200],
            "author_name": author.get("name", "unknown"),
            "committed_at": author.get("date", ""),
        })
    return out
