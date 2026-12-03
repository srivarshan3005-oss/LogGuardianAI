"""Live attachment verification over real sockets (no mocks inside the app).

Starts the real app plus a fake Ollama server that REPORTS WHAT IT RECEIVED, then:
  1. uploads a real PDF through the real isolated worker,
  2. asks a question and checks the PDF's text (with page label + citation instructions) and the
     untrusted-data note actually reached the model, while the stored message contains only the question,
  3. uploads an image and checks its pixels were sent in Ollama's `images` field,
  4. checks a hostile ZIP is reduced to a safe report.
Usage:  python scripts/verify_attachments_live.py   (needs PostgreSQL per DATABASE_URL)"""
import base64
import json
import os
import subprocess
import sys
import tempfile
import time
import uuid

import httpx

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tests.file_fixtures import make_image, make_pdf, make_zip   # noqa: E402

APP_PORT, OLLAMA_PORT = 8767, 11998
FAKE_OLLAMA = '''
import json
from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse
app = FastAPI()
@app.post("/api/chat")
async def chat(request: Request):
    body = await request.json()
    msgs = body["messages"]
    last = msgs[-1]
    report = {"system_has_untrusted_note": "untrusted DATA" in msgs[0]["content"],
              "has_attachment_block": "<attachment" in last["content"],
              "has_page_label": "[page 2]" in last["content"],
              "has_phrase": "PINEAPPLE-42" in last["content"],
              "question_last": last["content"].rstrip().endswith("What is the launch code?"),
              "images": len(last.get("images", [])), "image_b64_len": len(last.get("images", [""])[0]) if last.get("images") else 0}
    async def gen():
        yield json.dumps({"message": {"content": json.dumps(report)}, "done": False}) + "\\n"
        yield json.dumps({"message": {"content": ""}, "done": True, "prompt_eval_count": 1, "eval_count": 1}) + "\\n"
    return StreamingResponse(gen(), media_type="application/x-ndjson")
@app.get("/api/tags")
async def tags():
    return {"models": [{"name": "fake-llama:1b"}]}
'''


def wait_up(url):
    for _ in range(80):
        try:
            httpx.get(url, timeout=1)
            return
        except Exception:
            time.sleep(0.25)
    raise SystemExit(f"server did not start: {url}")


def sse_reply(text):
    out = ""
    for block in text.split("\n\n"):
        if block.startswith("event: delta"):
            out += json.loads(block.split("data: ", 1)[1])["text"]
    return out


def main():
    uploads = tempfile.mkdtemp(prefix="lg-live-uploads-")
    env = {**os.environ, "OLLAMA_ENABLED": "true", "OLLAMA_BASE_URL": f"http://127.0.0.1:{OLLAMA_PORT}", "OLLAMA_MODEL": "fake-llama:1b",
           "WORKFLOW_SCHEDULER_ENABLED": "false", "INFRASTRUCTURE_SYNC_ENABLED": "false", "AI_CHAT_PROVIDER_ORDER": '["ollama"]',
           "RATE_LIMIT_ENABLED": "false", "UPLOAD_DIR": uploads}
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
        conv = httpx.post(f"{base}/conversations", headers=h, json={}).json()["id"]

        # 1 + 2: real PDF -> real worker -> model receives cited context
        pdf = make_pdf(["Cover page with nothing useful.", "The launch code is PINEAPPLE-42. Keep it secret."])
        r = httpx.post(f"{base}/conversations/{conv}/attachments", headers=h, files={"file": ("brief.pdf", pdf, "application/pdf")}, timeout=60)
        assert r.status_code == 201, r.text
        att = r.json()
        print("uploaded:", att["filename"], att["kind"], "pages:", att["page_count"], "chars:", att["text_chars"])
        assert att["kind"] == "pdf" and att["page_count"] == 2
        r = httpx.post(f"{base}/conversations/{conv}/messages", headers=h, timeout=60,
                       json={"content": "What is the launch code?", "attachment_ids": [att["id"]]})
        received = json.loads(sse_reply(r.text))
        print("model received:", received)
        assert received["has_attachment_block"] and received["has_page_label"] and received["has_phrase"] and received["question_last"]
        assert received["system_has_untrusted_note"] and received["images"] == 0
        stored = httpx.get(f"{base}/conversations/{conv}", headers=h).json()["messages"][0]
        assert stored["content"] == "What is the launch code?" and stored["attachments"][0]["filename"] == "brief.pdf"
        print("stored user message has only the question + attachment reference: OK")

        # 3: image pixels go over the wire
        png = make_image("PNG", (30, 20))
        r = httpx.post(f"{base}/conversations/{conv}/attachments", headers=h, files={"file": ("shot.png", png, "image/png")}, timeout=60)
        assert r.status_code == 201, r.text
        r = httpx.post(f"{base}/conversations/{conv}/messages", headers=h, json={"content": "What is the launch code?"}, timeout=60)
        received = json.loads(sse_reply(r.text))
        print("model received (with image):", received)
        assert received["images"] == 1 and received["image_b64_len"] == len(base64.b64encode(png)) and received["has_phrase"]

        # 4: hostile zip -> safe report
        evil = make_zip({"ok.py": "print('hi')\n"}, lambda zf: zf.writestr("../../evil.txt", "owned"))
        r = httpx.post(f"{base}/conversations/{conv}/attachments", headers=h, files={"file": ("evil.zip", evil)}, timeout=60)
        zid = r.json()["id"]
        text = httpx.get(f"{base}/attachments/{zid}/text", headers=h).json()["text"]
        assert "path traversal" in text and "owned" not in text
        assert not os.path.exists(os.path.join(uploads, "..", "evil.txt"))
        stored_names = sorted(os.listdir(uploads))
        print("stored on disk (random names only):", stored_names)
        assert all(len(n) == 32 for n in stored_names)
        print("LIVE ATTACHMENTS VERIFIED")
    finally:
        for p in procs:
            p.terminate()


if __name__ == "__main__":
    main()
