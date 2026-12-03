"""Live streaming verification (no mocks inside the app): starts a slow fake Ollama
server and the real LogGuardian app over real sockets, then checks that
  1. tokens arrive incrementally over SSE (not buffered until the end), and
  2. closing the connection mid-answer saves the partial text with status "stopped".
Usage:  python scripts/verify_streaming_live.py   (needs PostgreSQL per DATABASE_URL)"""
import json
import os
import subprocess
import sys
import time
import uuid

import httpx

APP_PORT, OLLAMA_PORT = 8765, 11999
FAKE_OLLAMA = f'''
import asyncio, json
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
app = FastAPI()
@app.post("/api/chat")
async def chat():
    async def gen():
        for i in range(8):
            yield json.dumps({{"message": {{"content": f"tok{{i}} "}}, "done": False}}) + "\\n"
            await asyncio.sleep(0.4)
        yield json.dumps({{"message": {{"content": ""}}, "done": True, "prompt_eval_count": 12, "eval_count": 8}}) + "\\n"
    return StreamingResponse(gen(), media_type="application/x-ndjson")
@app.get("/api/tags")
async def tags():
    return {{"models": [{{"name": "fake-llama:1b"}}]}}
'''


def wait_up(url, tries=60):
    for _ in range(tries):
        try:
            httpx.get(url, timeout=1)
            return
        except Exception:
            time.sleep(0.25)
    raise SystemExit(f"server did not start: {url}")


def main():
    env = {**os.environ, "OLLAMA_ENABLED": "true", "OLLAMA_BASE_URL": f"http://127.0.0.1:{OLLAMA_PORT}",
           "OLLAMA_MODEL": "fake-llama:1b", "WORKFLOW_SCHEDULER_ENABLED": "false", "INFRASTRUCTURE_SYNC_ENABLED": "false",
           "AI_CHAT_PROVIDER_ORDER": '["ollama"]', "RATE_LIMIT_ENABLED": "false"}
    procs = []
    try:
        procs.append(subprocess.Popen([sys.executable, "-c", FAKE_OLLAMA + f"\nimport uvicorn; uvicorn.run(app, port={OLLAMA_PORT}, log_level='error')"], env=env))
        procs.append(subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(APP_PORT), "--log-level", "warning"], env=env))
        wait_up(f"http://127.0.0.1:{OLLAMA_PORT}/api/tags")
        wait_up(f"http://127.0.0.1:{APP_PORT}/")
        base = f"http://127.0.0.1:{APP_PORT}/api"
        u = f"live{uuid.uuid4().hex[:8]}"
        tok = httpx.post(f"{base}/auth/register", json={"username": u, "email": f"{u}@example.com", "password": "TestPass123"}).json()["access_token"]
        h = {"Authorization": f"Bearer {tok}"}
        conv = httpx.post(f"{base}/conversations", headers=h, json={}).json()

        # 1. incremental delivery
        arrivals = []
        with httpx.stream("POST", f"{base}/conversations/{conv['id']}/messages", headers=h, json={"content": "say tokens"}, timeout=30) as r:
            event = None
            for line in r.iter_lines():
                if line.startswith("event: "):
                    event = line[7:]
                elif line.startswith("data: ") and event == "delta":
                    arrivals.append(time.perf_counter())
        spread = arrivals[-1] - arrivals[0]
        print(f"deltas={len(arrivals)} first->last spread={spread:.2f}s")
        assert len(arrivals) == 8 and spread > 2.0, "tokens were buffered, not streamed"
        detail = httpx.get(f"{base}/conversations/{conv['id']}", headers=h).json()
        a = detail["messages"][-1]
        print("saved:", a["status"], a["provider"], a["model"], a["prompt_tokens"], a["completion_tokens"])
        assert a["status"] == "complete" and a["content"].startswith("tok0 tok1") and (a["prompt_tokens"], a["completion_tokens"]) == (12, 8)

        # 2. client disconnect mid-stream (what the Stop button does)
        conv2 = httpx.post(f"{base}/conversations", headers=h, json={}).json()
        got = 0
        with httpx.stream("POST", f"{base}/conversations/{conv2['id']}/messages", headers=h, json={"content": "stop me"}, timeout=30) as r:
            event = None
            for line in r.iter_lines():
                if line.startswith("event: "):
                    event = line[7:]
                elif line.startswith("data: ") and event == "delta":
                    got += 1
                    if got == 2:
                        break   # leaving the context manager closes the connection
        time.sleep(1.5)
        msgs = httpx.get(f"{base}/conversations/{conv2['id']}", headers=h).json()["messages"]
        part = msgs[-1]
        print("after stop:", part["role"], part["status"], repr(part["content"]))
        assert part["role"] == "assistant" and part["status"] == "stopped" and 0 < len(part["content"]) < 40
        # and the conversation is usable again
        r = httpx.post(f"{base}/conversations/{conv2['id']}/messages", headers=h, json={"content": "again"}, timeout=30)
        assert r.status_code == 200 and "event: done" in r.text
        print("LIVE STREAMING VERIFIED")
    finally:
        for p in procs:
            p.terminate()


if __name__ == "__main__":
    main()
