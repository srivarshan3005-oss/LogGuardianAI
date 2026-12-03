#!/usr/bin/env python3
"""Verify a REAL Ollama server and model, with no third-party packages.

    python scripts/verify_ollama.py --model llama3.2 [--url http://127.0.0.1:11434] [--report reports/windows/ollama-report.json]

What it proves (each step is recorded PASSED / FAILED; nothing is assumed):
  1. the server answers and reports its version
  2. the requested model is actually installed
  3. a non-streaming generation returns non-empty text
  4. a streaming chat returns several incremental chunks and a final "done" marker
  5. an unknown model is rejected (the server is not accepting anything blindly)
  6. what hardware served the model (CPU vs GPU memory), from /api/ps

What it deliberately does NOT claim: that the answers are *good*. Model quality is a human judgement; the exact words
returned are printed so you can read them. Exit code 0 only if every step passed.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request

results: list[dict] = []


def record(name: str, ok: bool, detail: str = "") -> bool:
    results.append({"name": name, "status": "PASSED" if ok else "FAILED", "detail": detail})
    print(f"[{'PASSED' if ok else 'FAILED':6}] {name}" + (f" - {detail}" if detail else ""), flush=True)
    return ok


def call(url: str, payload: dict | None = None, timeout: float = 120.0):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"} if data else {})
    return urllib.request.urlopen(req, timeout=timeout)


def model_matches(installed: str, wanted: str) -> bool:
    return installed == wanted or installed == wanted + ":latest" or (":" not in wanted and installed.split(":")[0] == wanted)


def run(url: str, model: str, timeout: float) -> dict:
    base = url.rstrip("/")
    meta: dict = {"url": base, "model": model, "started": time.strftime("%Y-%m-%dT%H:%M:%S%z")}

    try:
        with call(base + "/api/version", timeout=10) as r:
            version = json.loads(r.read()).get("version", "")
        meta["server_version"] = version
        if not record("server reachable and reports a version", bool(version), version):
            return meta
    except Exception as e:  # noqa: BLE001 - report any transport failure plainly
        record("server reachable and reports a version", False, f"{type(e).__name__}: {e} (is Ollama running? try: ollama serve)")
        return meta

    try:
        with call(base + "/api/tags", timeout=15) as r:
            installed = [m.get("name", "") for m in json.loads(r.read()).get("models", [])]
        meta["installed_models"] = installed
        if not record(f"model '{model}' is installed", any(model_matches(i, model) for i in installed),
                      "installed: " + (", ".join(installed) or "(none)") + ("" if any(model_matches(i, model) for i in installed) else f"  -> run: ollama pull {model}")):
            return meta
    except Exception as e:  # noqa: BLE001
        record(f"model '{model}' is installed", False, f"{type(e).__name__}: {e}")
        return meta

    try:
        t0 = time.monotonic()
        with call(base + "/api/generate", {"model": model, "prompt": "Reply with the single word PONG.", "stream": False,
                                            "options": {"temperature": 0, "num_predict": 24}}, timeout) as r:
            body = json.loads(r.read())
        text = (body.get("response") or "").strip()
        meta["generate_seconds"] = round(time.monotonic() - t0, 2)
        meta["generate_text"] = text[:200]
        meta["eval_count"] = body.get("eval_count")
        record("non-streaming generation returns non-empty text", bool(text), f"{meta['generate_seconds']}s, reply={text[:80]!r}")
    except Exception as e:  # noqa: BLE001
        record("non-streaming generation returns non-empty text", False, f"{type(e).__name__}: {e}")

    try:
        chunks, final, parts = 0, False, []
        t0 = time.monotonic()
        with call(base + "/api/chat", {"model": model, "stream": True, "options": {"temperature": 0, "num_predict": 48},
                                        "messages": [{"role": "user", "content": "Count from one to five in words."}]}, timeout) as r:
            for line in r:
                if not line.strip():
                    continue
                obj = json.loads(line)
                piece = (obj.get("message") or {}).get("content", "")
                if piece:
                    chunks += 1
                    parts.append(piece)
                if obj.get("done"):
                    final = True
        meta["stream_chunks"] = chunks
        meta["stream_text"] = "".join(parts)[:300]
        record("streaming chat yields several incremental chunks and a final done", chunks >= 2 and final,
               f"{chunks} chunks in {round(time.monotonic() - t0, 2)}s, done={final}, text={''.join(parts)[:80]!r}")
    except Exception as e:  # noqa: BLE001
        record("streaming chat yields several incremental chunks and a final done", False, f"{type(e).__name__}: {e}")

    try:
        call(base + "/api/generate", {"model": "lg-definitely-not-installed-xyz", "prompt": "x", "stream": False}, 30).read()
        record("unknown model is rejected", False, "server accepted a model that does not exist")
    except urllib.error.HTTPError as e:
        record("unknown model is rejected", e.code in (400, 404), f"HTTP {e.code}")
    except Exception as e:  # noqa: BLE001
        record("unknown model is rejected", False, f"{type(e).__name__}: {e}")

    try:
        with call(base + "/api/ps", timeout=10) as r:
            running = json.loads(r.read()).get("models", [])
        mine = next((m for m in running if model_matches(m.get("name", ""), model)), None)
        if mine:
            total, vram = int(mine.get("size", 0)), int(mine.get("size_vram", 0))
            where = "GPU" if total and vram >= total else ("partly GPU" if vram else "CPU only")
            meta["processor"] = where
            meta["model_size_mb"] = round(total / 1e6)
            record("hardware that served the model is reported", True, f"{where}, model {round(total / 1e6)} MB, vram {round(vram / 1e6)} MB")
        else:
            record("hardware that served the model is reported", False, "model not listed by /api/ps (unloaded already?)")
    except Exception as e:  # noqa: BLE001
        record("hardware that served the model is reported", False, f"{type(e).__name__}: {e}")
    return meta


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="http://127.0.0.1:11434")
    ap.add_argument("--model", required=True)
    ap.add_argument("--timeout", type=float, default=300.0, help="seconds allowed per generation (first load of a model can be slow)")
    ap.add_argument("--report", default="")
    a = ap.parse_args()
    meta = run(a.url, a.model, a.timeout)
    failed = [r for r in results if r["status"] == "FAILED"]
    print(f"\n{len(results)} steps, {len(failed)} failed")
    if a.report:
        import pathlib
        path = pathlib.Path(a.report)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"meta": meta, "results": results}, indent=1), encoding="utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
