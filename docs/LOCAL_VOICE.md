# Local voice (offline speech-to-text and text-to-speech)

Free, open-source, no account, no cloud. Audio and text never leave the machine when these engines are used.

| Direction | Engine | Model |
|---|---|---|
| Speech to text | Whisper, ONNX export, run by [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) | `tiny.en` (English; about 118 MB download) |
| Text to speech | [Piper](https://github.com/rhasspy/piper) | `en-us-lessac-low` |

## Install
```powershell
.\setup.ps1 -WithVoice          # Windows
```
```bash
pip install -r backend/requirements-voice.txt
cd backend && python scripts/install_local_voice.py      # --check reports status; --dest changes the folder
```
The installer downloads from GitHub release assets over HTTPS, checks each file against a pinned SHA-256 **before** extracting, refuses archive
members that escape the target folder, and removes a download whose hash does not match. Re-running is safe. FFmpeg is needed only to decode
browser recordings (WebM/Ogg/MP3/M4A); WAV works without it.

## How it behaves
* The existing `/api/multimodal/transcribe` and `/api/multimodal/speech` endpoints use the **local engine first**. The OpenAI provider is only used
  when you pass `engine=openai`, or in `auto` mode when no local engine is installed. With neither, the endpoint returns a clear 503; nothing is faked.
* `engine=local` never falls back to a cloud provider.
* `GET /api/multimodal/capabilities` reports `local_speech_to_text` / `local_text_to_speech` availability and the installed voices.
* In the assistant, the microphone button records up to 60 s and the "Read response aloud" button uses Piper when it is available
  (otherwise the browser's own speech synthesis).

## Limits and safety
Audio is capped by `MULTIMODAL_MAX_AUDIO_BYTES` / `MULTIMODAL_MAX_AUDIO_SECONDS`; text for speech by `LOCAL_TTS_MAX_CHARS`. File type is checked by signature, not by
the client's label. Non-WAV audio is decoded by FFmpeg reading stdin with an explicit input format and `-protocol_whitelist pipe`, so a crafted file cannot
make FFmpeg open files or URLs. Piper runs without a shell, with a scrubbed environment and a fixed model path chosen from a directory listing (clients supply only a
validated voice *name*). Transcripts and speech text are not logged; the audit log records sizes and the engine only.

## Verified here / not verified
* **PASSED (real engines, no mocks):** Piper speaks a sentence, the WAV is downloaded through the API, Whisper transcribes it back (at least 80 % of the words match);
  WebM/Opus recorded the way a browser does it; silence; malformed/spoofed/oversized audio; hostile text; cross-user file access. 14 tests in `backend/tests/test_local_voice.py`.
* **Fixed along the way:** browser `MediaRecorder` WebM has no duration in its header, and the existing duration check rejected it. It now measures the decoded length.
* **NOT VERIFIED:** a real microphone in a real browser; audio *playback* in a browser; other languages (only `tiny.en` was tested; `tiny.en` is weaker than larger Whisper models on accents and noise);
  Windows (a pinned Piper Windows build and sherpa-onnx wheels exist, but nothing was run on Windows).
