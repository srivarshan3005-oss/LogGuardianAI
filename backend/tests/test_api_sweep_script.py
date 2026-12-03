"""Logic tests for e2e/api_sweep.py against a FAKE API with deliberately planted defects.

They prove the sweep reports FAILED when a route leaks to anonymous callers, answers 500, or is unexpectedly public, and
PASSED on a well-behaved API. They prove nothing about the real application - run e2e/run_e2e.py for that.
"""
import importlib.util
import json
import pathlib
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

SCRIPT = pathlib.Path(__file__).resolve().parents[2] / "e2e" / "api_sweep.py"
spec = importlib.util.spec_from_file_location("api_sweep", SCRIPT)
sweep = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sweep)

SECURE = [{"OAuth2PasswordBearer": []}]


def spec_for(extra_public=False):
    paths = {
        "/api/auth/login": {"post": {}},
        "/api/auth/register": {"post": {}},
        "/api/health": {"get": {}},
        "/api/things": {"get": {"security": SECURE}, "post": {"security": SECURE}},
        "/api/things/{thing_id}": {"get": {"security": SECURE, "parameters": [{"name": "thing_id", "in": "path", "schema": {"type": "string"}}]}},
        "/api/admin/stats": {"get": {"security": SECURE}},
    }
    if extra_public:
        paths["/api/secret-dump"] = {"get": {}}          # public but not on the allowlist
    return {"paths": paths}


def make_api(*, leak_anonymous=False, crash_for_admin=False, extra_public=False):
    state = {"users": 0}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, obj):
            body = json.dumps(obj).encode()
            self.send_response(code); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

        def _auth(self):
            h = self.headers.get("Authorization", "")
            return {"Bearer admin-token": "admin", "Bearer user-token": "user"}.get(h)

        def handle_any(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n:
                self.rfile.read(n)
            path = self.path.split("?")[0]
            if path == "/openapi.json":
                return self._send(200, spec_for(extra_public))
            if path == "/api/health":
                return self._send(200, {"ok": True})
            if path == "/api/secret-dump":
                return self._send(200, {"leak": True})
            if path == "/api/auth/register":
                return self._send(201, {"access_token": "user-token"})
            role = self._auth()
            if role is None:
                if leak_anonymous and path == "/api/things":
                    return self._send(200, [])
                return self._send(401, {"detail": "Not authenticated"})
            if path == "/api/admin/stats":
                return self._send(403, {}) if role != "admin" else self._send(200, {"n": 1})
            if path == "/api/things" and crash_for_admin and role == "admin" and self.command == "GET":
                return self._send(500, {"detail": "boom"})
            return self._send(200, [])

        do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = handle_any

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


class ApiSweepTests(unittest.TestCase):
    def run_sweep(self, **kw):
        srv = make_api(**kw)
        out = {}
        try:
            sweep.run(f"http://127.0.0.1:{srv.server_port}", "admin-token", lambda n, s, d="": out.__setitem__(n, (s, d)))
        finally:
            srv.shutdown(); srv.server_close()
        return out

    def test_well_behaved_api_passes_every_check_and_reports_admin_only_routes(self):
        out = self.run_sweep()
        self.assertEqual({s for s, _ in out.values()}, {"PASSED"}, out)
        self.assertIn("1 of 2 GET endpoints are admin-only", out["api-sweep: ordinary-user GET sweep has no server errors"][1])

    def test_anonymous_leak_is_detected(self):
        out = self.run_sweep(leak_anonymous=True)
        status, detail = out["api-sweep: anonymous requests are rejected on every protected route"]
        self.assertEqual(status, "FAILED")
        self.assertIn("/api/things", detail)

    def test_server_error_for_admin_is_detected(self):
        out = self.run_sweep(crash_for_admin=True)
        self.assertEqual(out["api-sweep: admin GET sweep has no server errors"][0], "FAILED")

    def test_unexpected_public_route_is_detected(self):
        out = self.run_sweep(extra_public=True)
        status, detail = out["api-sweep: only the expected routes are public"]
        self.assertEqual(status, "FAILED")
        self.assertIn("/api/secret-dump", detail)

    def test_path_parameters_are_filled_and_unreachable_server_reports_failure(self):
        self.assertEqual(sweep.fill_path("/a/{x}/b/{n}", [{"name": "n", "in": "path", "schema": {"type": "integer"}}]),
                         "/a/00000000-0000-0000-0000-000000000000/b/1")
        out = {}
        sweep.run("http://127.0.0.1:9", "t", lambda n, s, d="": out.__setitem__(n, (s, d)))
        self.assertEqual(out["api-sweep: OpenAPI spec is reachable"][0], "FAILED")


if __name__ == "__main__":
    unittest.main()
