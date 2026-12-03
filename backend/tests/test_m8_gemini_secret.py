import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.ai.providers.gemini_provider import GeminiProvider


def _fake_provider_server(captured, status_code=200):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            captured["path"] = self.path
            captured["headers"] = dict(self.headers)
            captured["body"] = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            body = json.dumps({"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}).encode()
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_port}/v1beta/models"


@pytest.mark.asyncio
async def test_gemini_one_shot_uses_header_and_never_url_query(monkeypatch):
    secret = "test-gemini-secret-not-for-logs"
    captured = {}
    server, base_url = _fake_provider_server(captured)
    monkeypatch.setattr("app.config.settings.google_api_key", secret)
    monkeypatch.setattr("app.config.settings.google_api_base", base_url)
    try:
        result = await GeminiProvider().complete(system="system", prompt="hello")
    finally:
        server.shutdown()
        server.server_close()
    assert result == "ok"
    assert secret not in captured["path"]
    assert "key=" not in captured["path"]
    assert captured["headers"].get("x-goog-api-key") == secret


@pytest.mark.asyncio
async def test_gemini_provider_error_does_not_log_secret(monkeypatch, caplog):
    secret = "test-gemini-secret-not-for-logs"
    captured = {}
    server, base_url = _fake_provider_server(captured, status_code=403)
    monkeypatch.setattr("app.config.settings.google_api_key", secret)
    monkeypatch.setattr("app.config.settings.google_api_base", base_url)
    try:
        with caplog.at_level("WARNING", logger="logguardian.ai"):
            result = await GeminiProvider().complete(system="system", prompt="hello")
    finally:
        server.shutdown()
        server.server_close()
    assert result is None
    assert secret not in caplog.text
    assert secret not in captured["path"]
