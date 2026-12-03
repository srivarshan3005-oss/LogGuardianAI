"""Logic tests for scripts/verify_ollama.py against a FAKE server that speaks Ollama's HTTP protocol.

This proves the verification script reports PASSED/FAILED correctly (including for broken servers). It does NOT prove
anything about real Ollama or any real model - that is what running the script against a real server is for.
"""
import importlib.util
import json
import pathlib
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

SCRIPT = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "verify_ollama.py"
spec = importlib.util.spec_from_file_location("verify_ollama", SCRIPT)
vo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vo)


def make_server(models=("fake:latest",), empty_reply=False, one_chunk=False, accept_unknown=False):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, obj):
            body = json.dumps(obj).encode()
            self.send_response(code); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

        def do_GET(self):
            if self.path == "/api/version":
                self._send(200, {"version": "0.0.fake"})
            elif self.path == "/api/tags":
                self._send(200, {"models": [{"name": m} for m in models]})
            elif self.path == "/api/ps":
                self._send(200, {"models": [{"name": models[0], "size": 1000, "size_vram": 0}]})
            else:
                self._send(404, {})

        def do_POST(self):
            req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            known = req["model"] in models or (req["model"] + ":latest") in models   # Ollama resolves "name" -> "name:latest"
            if not known and not accept_unknown:
                return self._send(404, {"error": "model not found"})
            if self.path == "/api/generate":
                return self._send(200, {"response": "" if empty_reply else "PONG", "eval_count": 3})
            self.send_response(200); self.end_headers()
            pieces = ["one"] if one_chunk else ["one", " two", " three"]
            for p in pieces:
                self.wfile.write((json.dumps({"message": {"content": p}, "done": False}) + "\n").encode())
            self.wfile.write((json.dumps({"message": {"content": ""}, "done": True}) + "\n").encode())

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


class VerifyOllamaScriptTests(unittest.TestCase):
    def run_against(self, **kw):
        srv = make_server(**kw)
        try:
            vo.results.clear()
            vo.run(f"http://127.0.0.1:{srv.server_port}", "fake", 10)
            return {r["name"]: r["status"] for r in vo.results}
        finally:
            srv.shutdown(); srv.server_close()

    def test_healthy_server_passes_every_step(self):
        out = self.run_against()
        self.assertEqual(set(out.values()), {"PASSED"}, out)
        self.assertEqual(len(out), 6)

    def test_empty_generation_is_a_failure(self):
        self.assertEqual(self.run_against(empty_reply=True)["non-streaming generation returns non-empty text"], "FAILED")

    def test_non_streaming_server_is_a_failure(self):
        self.assertEqual(self.run_against(one_chunk=True)["streaming chat yields several incremental chunks and a final done"], "FAILED")

    def test_server_accepting_unknown_models_is_a_failure(self):
        # a server that never rejects anything cannot be trusted as evidence
        self.assertEqual(self.run_against(accept_unknown=True)["unknown model is rejected"], "FAILED")

    def test_missing_model_stops_early_with_install_hint(self):
        out = self.run_against(models=("other:latest",))
        self.assertEqual(out["model 'fake' is installed"], "FAILED")
        self.assertNotIn("non-streaming generation returns non-empty text", out)
        self.assertIn("ollama pull fake", [r for r in vo.results if "installed" in r["name"]][0]["detail"])

    def test_unreachable_server_fails_cleanly(self):
        vo.results.clear()
        vo.run("http://127.0.0.1:9", "fake", 3)         # discard port: nothing listens
        self.assertEqual(vo.results[0]["status"], "FAILED")
        self.assertEqual(len(vo.results), 1)

    def test_model_matching_rules(self):
        self.assertTrue(vo.model_matches("llama3.2:latest", "llama3.2"))
        self.assertTrue(vo.model_matches("llama3.2:3b", "llama3.2"))
        self.assertFalse(vo.model_matches("llama3.2:3b", "llama3.2:1b"))


if __name__ == "__main__":
    unittest.main()
