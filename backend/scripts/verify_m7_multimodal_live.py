#!/usr/bin/env python3
"""Live Milestone 7 HTTP verification.

Required: running API, PostgreSQL migrations at head, M7_BASE_URL, M7_TOKEN,
M7_CONVERSATION_ID. Optional cross-user check: M7_SECOND_TOKEN.
Paid provider calls are opt-in with M7_RUN_PAID_PROVIDER_CHECKS=true and require
OpenAI configuration plus recorded organization consent. The script never logs tokens.
Exit: 0 all selected checks passed; 2 required checks blocked; 1 failed.
"""
from __future__ import annotations

import os
from pathlib import Path

import httpx

BASE = os.getenv("M7_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
TOKEN = os.getenv("M7_TOKEN", "")
CONVERSATION = os.getenv("M7_CONVERSATION_ID", "")
SECOND_TOKEN = os.getenv("M7_SECOND_TOKEN", "")
RUN_PAID = os.getenv("M7_RUN_PAID_PROVIDER_CHECKS", "false").lower() == "true"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def main() -> int:
    if not TOKEN or not CONVERSATION:
        print("BLOCKED: set M7_TOKEN and M7_CONVERSATION_ID for an owned test conversation.")
        return 2
    headers = {"Authorization": f"Bearer {TOKEN}"}
    blocked = False
    try:
        with httpx.Client(base_url=BASE, timeout=60.0, follow_redirects=False) as client:
            health = client.get("/health")
            require(health.status_code == 200, f"API health returned {health.status_code}")
            caps = client.get("/api/multimodal/capabilities", headers=headers)
            require(caps.status_code == 200, f"Capabilities returned {caps.status_code}")
            print("PASS: authenticated capability discovery")

            # Upload a real PNG through the existing authenticated attachment pipeline.
            png = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000b49444154789c636000020000050001a5f645400000000049454e44ae426082")
            uploaded = client.post(f"/api/conversations/{CONVERSATION}/attachments", headers=headers,
                                   files={"file": ("m7-pixel.png", png, "image/png")})
            require(uploaded.status_code == 201, f"Image upload returned {uploaded.status_code}: {uploaded.text[:200]}")
            attachment_id = uploaded.json()["id"]
            own = client.get(f"/api/attachments/{attachment_id}", headers=headers)
            require(own.status_code == 200, "Owner could not read uploaded image metadata")
            print("PASS: image upload and owner authorization")

            exported = client.post("/api/multimodal/files", headers=headers, json={
                "conversation_id": CONVERSATION, "filename": "m7-live-check", "format": "md",
                "content": "# Milestone 7 live verification\\n\\nGenerated over authenticated HTTP."})
            require(exported.status_code == 200, f"File creation returned {exported.status_code}: {exported.text[:200]}")
            file_id = exported.json()["id"]
            downloaded = client.get(f"/api/multimodal/files/{file_id}", headers=headers)
            require(downloaded.status_code == 200 and b"Milestone 7" in downloaded.content,
                    "Generated file download did not return expected content")
            print("PASS: generated Markdown creation and authorized download")

            if SECOND_TOKEN:
                foreign = client.get(f"/api/multimodal/files/{file_id}", headers={"Authorization": f"Bearer {SECOND_TOKEN}"})
                require(foreign.status_code == 404, "Cross-user generated-file access was not denied")
                foreign_attachment = client.get(f"/api/attachments/{attachment_id}", headers={"Authorization": f"Bearer {SECOND_TOKEN}"})
                require(foreign_attachment.status_code == 404, "Cross-user attachment access was not denied")
                print("PASS: cross-user file and attachment access denied")
            else:
                blocked = True
                print("BLOCKED: set M7_SECOND_TOKEN to verify cross-user isolation.")

            if RUN_PAID:
                vision_models = [item["model"] for item in caps.json().get("verified_vision_models", []) if item.get("provider") == "openai"]
                if caps.json().get("image_pixel_transmission_enabled") and vision_models:
                    with client.stream("POST", f"/api/conversations/{CONVERSATION}/messages", headers=headers, json={
                        "content": "Describe the attached test image briefly.", "attachment_ids": [attachment_id],
                        "provider": "openai", "model": vision_models[0], "fallback": False}) as response:
                        require(response.status_code == 200, f"Vision chat returned {response.status_code}")
                        active_event = ""; done = False; error = False
                        for line in response.iter_lines():
                            if line.startswith("event: "):
                                active_event = line[7:]
                            elif line == "":
                                done = done or active_event == "done"
                                error = error or active_event == "error"
                        require(done and not error, "Image analysis did not complete successfully")
                    print("PASS: vision-capable provider processed an image-bearing chat turn")
                else:
                    blocked = True
                    print("BLOCKED: enable IMAGE_EXTERNAL_AI_ENABLED, record org consent and configure a verified OpenAI vision model for live image analysis.")
                audio_fixture = os.getenv("M7_AUDIO_FIXTURE", "")
                if not audio_fixture or not Path(audio_fixture).is_file():
                    blocked = True
                    print("BLOCKED: set M7_AUDIO_FIXTURE to a real speech sample before paid STT verification.")
                else:
                    audio_path = Path(audio_fixture)
                    suffix = audio_path.suffix.lower()
                    mime = {".wav": "audio/wav", ".mp3": "audio/mpeg", ".webm": "audio/webm", ".m4a": "audio/mp4", ".ogg": "audio/ogg", ".flac": "audio/flac"}.get(suffix)
                    require(mime is not None, "M7_AUDIO_FIXTURE must be WAV, MP3, WebM, M4A, OGG or FLAC")
                    transcription = client.post("/api/multimodal/transcribe", headers=headers,
                        data={"conversation_id": CONVERSATION}, files={"file": (audio_path.name, audio_path.read_bytes(), mime)})
                    require(transcription.status_code == 200, f"STT returned {transcription.status_code}: {transcription.text[:200]}")
                speech = client.post("/api/multimodal/speech", headers=headers,
                    data={"conversation_id": CONVERSATION, "text": "Milestone seven speech test", "voice": "alloy", "speed": "1"})
                require(speech.status_code == 200, f"TTS returned {speech.status_code}: {speech.text[:200]}")
                generated = client.post("/api/multimodal/images/generate", headers=headers,
                    json={"conversation_id": CONVERSATION, "prompt": "A simple blue geometric abstract icon on a white background"})
                require(generated.status_code == 200, f"Image generation returned {generated.status_code}: {generated.text[:200]}")
                print("PASS: configured OpenAI TTS and image-generation live calls; STT status shown above")
            else:
                blocked = True
                print("BLOCKED: paid provider checks skipped; set M7_RUN_PAID_PROVIDER_CHECKS=true only when charges are approved.")
    except (httpx.HTTPError, RuntimeError, ValueError, KeyError) as exc:
        print(f"FAIL: {exc}")
        return 1
    return 2 if blocked else 0


if __name__ == "__main__":
    raise SystemExit(main())
