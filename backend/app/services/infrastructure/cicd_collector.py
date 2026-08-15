"""
CI/CD collectors for GitHub Actions, GitLab CI, and Jenkins. GitHub Actions
reuses the same httpx-based REST-call convention as
app.integrations.github (this module does not duplicate GitHub OAuth/token
handling — it just points the same style of authenticated GET at the
Actions API instead of the repo-contents API). All three are read-only:
only GET requests are ever issued.
"""
from __future__ import annotations

import httpx

from app.models import InfrastructureConnection
from app.services.infrastructure import connections as conn_service

_TIMEOUT = 15


async def check_connection(conn: InfrastructureConnection) -> dict:
    if conn.connection_type == "github_actions":
        return await _check_github(conn)
    if conn.connection_type == "gitlab_ci":
        return await _check_gitlab(conn)
    if conn.connection_type == "jenkins":
        return await _check_jenkins(conn)
    return {"status": conn_service.STATUS_INVALID, "detail": f"Unsupported CI/CD type '{conn.connection_type}'."}


async def collect(conn: InfrastructureConnection) -> dict:
    if conn.connection_type == "github_actions":
        return await _collect_github(conn)
    if conn.connection_type == "gitlab_ci":
        return await _collect_gitlab(conn)
    if conn.connection_type == "jenkins":
        return await _collect_jenkins(conn)
    return {"status": "invalid", "detail": f"Unsupported CI/CD type '{conn.connection_type}'.", "runs": []}


# ---------------------------------------------------------------------------
# GitHub Actions
# ---------------------------------------------------------------------------

def _github_headers(conn: InfrastructureConnection) -> dict:
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    token = conn_service.get_secret(conn)
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


async def _check_github(conn: InfrastructureConnection) -> dict:
    cfg = conn.config or {}
    owner, repo = cfg.get("owner"), cfg.get("repo")
    if not owner or not repo:
        return {"status": conn_service.STATUS_INVALID, "detail": "config.owner and config.repo are required."}
    url = f"https://api.github.com/repos/{owner}/{repo}/actions/runs?per_page=1"
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.get(url, headers=_github_headers(conn))
    except httpx.HTTPError as exc:
        return {"status": conn_service.STATUS_UNAVAILABLE, "detail": f"Network error reaching GitHub: {exc}"}
    if resp.status_code == 404:
        return {"status": conn_service.STATUS_INVALID, "detail": f"{owner}/{repo} not found or inaccessible."}
    if resp.status_code == 401:
        return {"status": conn_service.STATUS_INVALID, "detail": "GitHub token rejected (401)."}
    if resp.status_code == 403:
        return {"status": conn_service.STATUS_UNAVAILABLE, "detail": "GitHub API rate limit exceeded."}
    if resp.status_code != 200:
        return {"status": conn_service.STATUS_UNAVAILABLE, "detail": f"GitHub API returned {resp.status_code}."}
    return {"status": conn_service.STATUS_CONNECTED, "detail": f"Connected to {owner}/{repo} Actions."}


async def _collect_github(conn: InfrastructureConnection) -> dict:
    cfg = conn.config or {}
    owner, repo = cfg.get("owner"), cfg.get("repo")
    if not owner or not repo:
        return {"status": "invalid", "detail": "config.owner and config.repo are required.", "runs": []}
    url = f"https://api.github.com/repos/{owner}/{repo}/actions/runs?per_page=20"
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.get(url, headers=_github_headers(conn))
    except httpx.HTTPError as exc:
        return {"status": "unavailable", "detail": f"Network error reaching GitHub: {exc}", "runs": []}
    if resp.status_code != 200:
        return {"status": "unavailable", "detail": f"GitHub API returned {resp.status_code}.", "runs": []}

    data = resp.json()
    runs = []
    for run in data.get("workflow_runs", []):
        runs.append({
            "id": run.get("id"),
            "name": run.get("name"),
            "status": run.get("status"),          # queued | in_progress | completed
            "conclusion": run.get("conclusion"),   # success | failure | cancelled | ...
            "branch": run.get("head_branch"),
            "commit_sha": run.get("head_sha"),
            "author": (run.get("actor") or {}).get("login"),
            "created_at": run.get("created_at"),
            "updated_at": run.get("updated_at"),
            "run_started_at": run.get("run_started_at"),
            "html_url": run.get("html_url"),
        })
    return {"status": "connected", "detail": None, "runs": runs}


# ---------------------------------------------------------------------------
# GitLab CI
# ---------------------------------------------------------------------------

async def _check_gitlab(conn: InfrastructureConnection) -> dict:
    cfg = conn.config or {}
    base_url = cfg.get("base_url", "https://gitlab.com")
    project_id = cfg.get("project_id")
    if not project_id:
        return {"status": conn_service.STATUS_INVALID, "detail": "config.project_id is required."}
    token = conn_service.get_secret(conn)
    headers = {"PRIVATE-TOKEN": token} if token else {}
    url = f"{base_url.rstrip('/')}/api/v4/projects/{project_id}/pipelines?per_page=1"
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.get(url, headers=headers)
    except httpx.HTTPError as exc:
        return {"status": conn_service.STATUS_UNAVAILABLE, "detail": f"Network error reaching GitLab: {exc}"}
    if resp.status_code == 401:
        return {"status": conn_service.STATUS_INVALID, "detail": "GitLab token rejected (401)."}
    if resp.status_code == 404:
        return {"status": conn_service.STATUS_INVALID, "detail": f"GitLab project {project_id} not found."}
    if resp.status_code != 200:
        return {"status": conn_service.STATUS_UNAVAILABLE, "detail": f"GitLab API returned {resp.status_code}."}
    return {"status": conn_service.STATUS_CONNECTED, "detail": f"Connected to GitLab project {project_id}."}


async def _collect_gitlab(conn: InfrastructureConnection) -> dict:
    cfg = conn.config or {}
    base_url = cfg.get("base_url", "https://gitlab.com")
    project_id = cfg.get("project_id")
    if not project_id:
        return {"status": "invalid", "detail": "config.project_id is required.", "runs": []}
    token = conn_service.get_secret(conn)
    headers = {"PRIVATE-TOKEN": token} if token else {}
    url = f"{base_url.rstrip('/')}/api/v4/projects/{project_id}/pipelines?per_page=20"
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.get(url, headers=headers)
    except httpx.HTTPError as exc:
        return {"status": "unavailable", "detail": f"Network error reaching GitLab: {exc}", "runs": []}
    if resp.status_code != 200:
        return {"status": "unavailable", "detail": f"GitLab API returned {resp.status_code}.", "runs": []}

    runs = []
    for p in resp.json():
        runs.append({
            "id": p.get("id"),
            "status": p.get("status"),  # success | failed | running | pending | canceled
            "branch": p.get("ref"),
            "commit_sha": p.get("sha"),
            "created_at": p.get("created_at"),
            "updated_at": p.get("updated_at"),
            "web_url": p.get("web_url"),
        })
    return {"status": "connected", "detail": None, "runs": runs}


# ---------------------------------------------------------------------------
# Jenkins
# ---------------------------------------------------------------------------

async def _check_jenkins(conn: InfrastructureConnection) -> dict:
    cfg = conn.config or {}
    base_url = cfg.get("base_url")
    if not base_url:
        return {"status": conn_service.STATUS_INVALID, "detail": "config.base_url is required."}
    auth = _jenkins_auth(conn)
    url = f"{base_url.rstrip('/')}/api/json"
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.get(url, auth=auth)
    except httpx.HTTPError as exc:
        return {"status": conn_service.STATUS_UNAVAILABLE, "detail": f"Network error reaching Jenkins: {exc}"}
    if resp.status_code == 401:
        return {"status": conn_service.STATUS_INVALID, "detail": "Jenkins credentials rejected (401)."}
    if resp.status_code != 200:
        return {"status": conn_service.STATUS_UNAVAILABLE, "detail": f"Jenkins returned {resp.status_code}."}
    return {"status": conn_service.STATUS_CONNECTED, "detail": "Connected to Jenkins."}


def _jenkins_auth(conn: InfrastructureConnection):
    secret = conn_service.get_secret(conn)
    if secret and ":" in secret:
        user, token = secret.split(":", 1)
        return (user, token)
    return None


async def _collect_jenkins(conn: InfrastructureConnection) -> dict:
    cfg = conn.config or {}
    base_url = cfg.get("base_url")
    job_names = cfg.get("job_names") or []
    if not base_url:
        return {"status": "invalid", "detail": "config.base_url is required.", "runs": []}
    auth = _jenkins_auth(conn)

    runs = []
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        for job in job_names:
            url = f"{base_url.rstrip('/')}/job/{job}/lastBuild/api/json"
            try:
                resp = await client.get(url, auth=auth)
            except httpx.HTTPError as exc:
                return {"status": "unavailable", "detail": f"Network error reaching Jenkins: {exc}", "runs": []}
            if resp.status_code != 200:
                continue  # this job has no builds yet, or isn't reachable — skip, don't fail the whole collection
            build = resp.json()
            runs.append({
                "job": job,
                "build_number": build.get("number"),
                "status": "building" if build.get("building") else (build.get("result") or "unknown").lower(),
                "duration_ms": build.get("duration"),
                "timestamp": build.get("timestamp"),
                "url": build.get("url"),
            })
    if not job_names:
        return {"status": "invalid", "detail": "config.job_names is empty — no jobs to collect.", "runs": []}
    return {"status": "connected", "detail": None, "runs": runs}
