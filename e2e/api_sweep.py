#!/usr/bin/env python3
"""Live, spec-driven sweep of EVERY route of a running LogGuardianAI backend. Standard library only.

The browser E2E proves pages render; pytest proves logic with an in-process client. This sweep covers the gap between them:
it talks to the real server over real HTTP, and derives the list of routes from the server's own /openapi.json, so a route
added tomorrow is covered automatically.

Checks (each recorded PASSED / FAILED, with offenders listed):
  1. public surface   every operation WITHOUT a security requirement must be on a small, explicit allowlist
                      (login, register, refresh, password reset, health, root, docs). Anything else is reported - review it.
  2. anonymous        every protected operation, called with NO credentials, must answer 401/403 (never 2xx, never 5xx)
  3. forged token     every protected operation with a garbage Bearer token must answer 401/403
  4. admin sweep      every protected parameterless GET as the admin must not return 5xx (no unhandled server error)
  5. user sweep       the same GETs as a freshly registered ordinary user: no 5xx; the number of admin-only endpoints is reported
                      (evidence that role checks are active, not an assertion about which endpoints SHOULD be admin-only)

Cross-organisation isolation (IDOR) is covered by the pytest suite (tests/test_phase7_idor_*.py, infrastructure and marketplace
isolation tests); this sweep does not claim to replace it.

    python e2e/api_sweep.py --api http://127.0.0.1:8000 --username admin --password '...'
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid

PUBLIC_ALLOWLIST = [
    r"^/$",
    r"^/api/auth/(login|register|refresh|forgot-password|reset-password)$",
    r"^/api/health(/ready)?$",
    r"^/(docs|redoc|openapi\.json|docs/oauth2-redirect)$",
]
METHODS = ("get", "post", "put", "patch", "delete")
PLACEHOLDER_UUID = "00000000-0000-0000-0000-000000000000"
MAX_LISTED = 12


def http(method: str, url: str, token: str | None = None, body: dict | None = None, form: dict | None = None, timeout: float = 30.0):
    """Return (status, text). Never raises for HTTP errors; returns (0, reason) for transport errors/timeouts."""
    headers = {}
    data = None
    if token:
        headers["Authorization"] = "Bearer " + token
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif method.upper() in ("POST", "PUT", "PATCH", "DELETE"):
        data = json.dumps(body if body is not None else {}).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(2048).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        try:
            return e.code, e.read(2048).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            return e.code, ""
    except Exception as e:  # noqa: BLE001 - timeouts, resets, refused
        return 0, f"{type(e).__name__}: {e}"


def fill_path(path: str, params: list[dict]) -> str:
    kinds = {p["name"]: (p.get("schema") or {}).get("type", "string") for p in params if p.get("in") == "path"}

    def sub(m: re.Match) -> str:
        name = m.group(1)
        return "1" if kinds.get(name) == "integer" else PLACEHOLDER_UUID
    return re.sub(r"\{([^}]+)\}", sub, path)


def operations(spec: dict):
    global_security = bool(spec.get("security"))
    for path, item in spec.get("paths", {}).items():
        shared = item.get("parameters", [])
        for m in METHODS:
            op = item.get(m)
            if op is None:          # an operation object may legitimately be empty; only a missing key means 'no such method'
                continue
            params = shared + op.get("parameters", [])
            yield {"method": m.upper(), "path": path, "params": params,
                   "secured": bool(op.get("security")) or global_security,
                   "has_path_params": "{" in path,
                   "required_query": any(p.get("in") == "query" and p.get("required") for p in params)}


def listed(items: list[str]) -> str:
    extra = f" (+{len(items) - MAX_LISTED} more)" if len(items) > MAX_LISTED else ""
    return "; ".join(items[:MAX_LISTED]) + extra


def run(api: str, admin_token: str, record, register_user: bool = True) -> None:
    """Run every check; report through record(name, status, detail)."""
    api = api.rstrip("/")
    code, text = http("GET", api + "/openapi.json")
    if code != 200:
        record("api-sweep: OpenAPI spec is reachable", "FAILED", f"GET /openapi.json -> {code} {text[:120]}")
        return
    spec = json.loads(text)
    ops = list(operations(spec))
    secured = [o for o in ops if o["secured"]]
    public = [o for o in ops if not o["secured"]]
    record("api-sweep: OpenAPI spec is reachable", "PASSED", f"{len(ops)} operations ({len(secured)} protected, {len(public)} public)")

    # 1. public surface
    allow = [re.compile(p) for p in PUBLIC_ALLOWLIST]
    unexpected = [f"{o['method']} {o['path']}" for o in public if not any(a.match(o["path"]) for a in allow)]
    record("api-sweep: only the expected routes are public", "PASSED" if not unexpected else "FAILED",
           ("all %d public operations are on the allowlist" % len(public)) if not unexpected else
           "NOT on the allowlist (confirm each is intentionally public, then add it to PUBLIC_ALLOWLIST): " + listed(unexpected))

    # 2. anonymous + 3. forged token
    for label, token, name in (("no credentials", None, "anonymous requests are rejected on every protected route"),
                               ("forged token", "not.a.real.token", "a forged bearer token is rejected on every protected route")):
        leaked, errors, odd = [], [], []
        for o in secured:
            url = api + fill_path(o["path"], o["params"])
            status, _ = http(o["method"], url, token, timeout=20)
            tag = f"{o['method']} {o['path']} -> {status}"
            if status in (401, 403):
                continue
            if 200 <= status < 300:
                leaked.append(tag)
            elif status >= 500 or status == 0:
                errors.append(tag)
            else:
                odd.append(tag)          # 404/405/422 before auth: not a leak, but worth a look
        bad = leaked + errors
        detail = f"{len(secured)} operations with {label}"
        if odd:
            detail += f"; {len(odd)} answered 4xx other than 401/403 (not a leak): {listed(odd)}"
        if bad:
            detail = f"ACCESSIBLE/ERRORING without valid credentials: {listed(bad)}"
        record("api-sweep: " + name, "PASSED" if not bad else "FAILED", detail)

    # 4. admin sweep, 5. ordinary-user sweep (parameterless GETs only: safe, repeatable, no side effects)
    gets = [o for o in secured if o["method"] == "GET" and not o["has_path_params"]]

    def sweep(token: str):
        server_errors, timeouts, statuses = [], [], {}
        for o in gets:
            status, _ = http("GET", api + o["path"], token, timeout=30)
            statuses[o["path"]] = status
            if status == 0:
                timeouts.append(o["path"])
            elif status >= 500:
                server_errors.append(f"GET {o['path']} -> {status}")
        return statuses, server_errors, timeouts

    admin_status, admin_errors, admin_timeouts = sweep(admin_token)
    ok_count = sum(1 for s in admin_status.values() if 200 <= s < 300)
    detail = f"{len(gets)} GET endpoints, {ok_count} answered 2xx"
    if admin_timeouts:
        detail += f"; {len(admin_timeouts)} timed out or were streaming (not failures): {listed(admin_timeouts)}"
    if admin_errors:
        detail = "server errors: " + listed(admin_errors)
    record("api-sweep: admin GET sweep has no server errors", "PASSED" if not admin_errors and ok_count > 0 else "FAILED",
           detail if ok_count > 0 else detail + " - no endpoint returned 2xx, the admin token may be invalid")

    if not register_user:
        return
    uname = "sweep_" + uuid.uuid4().hex[:8]
    pw = "Sweep-" + uuid.uuid4().hex[:10] + "!aA1"
    code, text = http("POST", api + "/api/auth/register", None,
                      {"username": uname, "email": uname + "@example.com", "password": pw})
    if code not in (200, 201):
        record("api-sweep: ordinary-user sweep", "WARNING", f"could not register a throwaway user (HTTP {code}: {text[:100]}); role sweep not run")
        return
    try:
        user_token = json.loads(text)["access_token"]
    except Exception:  # noqa: BLE001
        record("api-sweep: ordinary-user sweep", "WARNING", "registration response had no access_token; role sweep not run")
        return
    user_status, user_errors, _ = sweep(user_token)
    admin_only = [p for p, s in user_status.items() if s in (401, 403) and 200 <= admin_status.get(p, 0) < 300]
    detail = f"{len(admin_only)} of {len(gets)} GET endpoints are admin-only (user got 401/403, admin got 2xx)"
    if admin_only:
        detail += ": " + listed(admin_only)
    if user_errors:
        detail = "server errors as an ordinary user: " + listed(user_errors)
    record("api-sweep: ordinary-user GET sweep has no server errors", "PASSED" if not user_errors else "FAILED", detail)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    ap.add_argument("--username", required=True)
    ap.add_argument("--password", required=True)
    ap.add_argument("--no-register", action="store_true", help="skip creating a throwaway ordinary user")
    a = ap.parse_args()
    status, text = http("POST", a.api.rstrip("/") + "/api/auth/login", form={"username": a.username, "password": a.password})
    if status != 200:
        print(f"login failed: HTTP {status} {text[:160]}")
        return 2
    token = json.loads(text)["access_token"]
    results = []

    def record(name, st, detail=""):
        results.append(st)
        print(f"[{st:7}] {name} - {detail}")
    run(a.api, token, record, register_user=not a.no_register)
    return 1 if "FAILED" in results else 0


if __name__ == "__main__":
    sys.exit(main())
