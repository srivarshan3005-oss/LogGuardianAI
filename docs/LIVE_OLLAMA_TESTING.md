# Testing against a real Ollama server

`backend/tests/live/test_ollama_live.py` talks to a **real** Ollama and is skipped unless `LG_LIVE_OLLAMA_URL` and `LG_LIVE_OLLAMA_MODEL` are set.
```bash
ollama pull llama3.2
LG_LIVE_OLLAMA_URL=http://127.0.0.1:11434 LG_LIVE_OLLAMA_MODEL=llama3.2 python -m pytest tests/live -q      # from backend/
```
Covered: incremental NDJSON streaming and usage, model list, `model_not_found` with an install hint, unreachable server, stopping mid-stream, end-to-end SSE through the chat API with persistence,
a provider-side abort keeping the partial text, plus live data-interpretation and website-draft paths. Assertions are about **shape**, never content, so they hold for any model.

## What the release run used
No model registry is reachable from the verification environment, so a **random-weight 120 K-parameter llama-architecture model** was generated locally
(`backend/scripts/make_tiny_ollama_model.py`) and loaded into the real Ollama 0.40.19 binary. It proves the protocol, streaming, error mapping and plumbing. It produces gibberish, so it proves **nothing** about answer quality, latency, memory use or
vision on real models. Run the command above with a real model on your hardware for that.
