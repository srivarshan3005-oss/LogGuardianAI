"""Local offline voice (Whisper via sherpa-onnx, Piper) - REAL engines, no mocks.

Skipped (reported BLOCKED) when the engines are not installed:
    pip install -r requirements-voice.txt && python scripts/install_local_voice.py
With LG_REQUIRE_LOCAL_VOICE=1 a missing engine is a hard failure instead.
"""
import io
import os
import re
import subprocess
import uuid
import wave
from pathlib import Path

import pytest

from app.config import settings
from app.services import local_voice as lv

VOICE_DIR = Path(os.environ.get("LG_VOICE_DIR", Path(__file__).resolve().parent.parent / "data" / "voice"))


@pytest.fixture()
def engines(monkeypatch):
    monkeypatch.setattr(settings, "local_stt_model_dir", str(VOICE_DIR / "sherpa-onnx-whisper-tiny.en"))
    monkeypatch.setattr(settings, "local_tts_piper_binary", str(VOICE_DIR / "piper" / "piper"))
    monkeypatch.setattr(settings, "local_tts_voices_dir", str(VOICE_DIR / "voices"))
    lv.reset_for_tests()
    ok = lv.stt_status().available and lv.tts_status().available
    if not ok:
        msg = "BLOCKED: local voice engines not installed: %s | %s" % (lv.stt_status().detail, lv.tts_status().detail)
        if os.environ.get("LG_REQUIRE_LOCAL_VOICE") == "1":
            pytest.fail(msg)
        pytest.skip(msg)


@pytest.fixture()
def conv(client, auth_headers):
    h = auth_headers[0]
    c = client.post("/api/conversations", headers=h, json={}).json()
    return h, c["id"]


def _speak(client, h, cid, text, **extra):
    r = client.post("/api/multimodal/speech", headers=h, data={"conversation_id": cid, "text": text, **extra})
    return r


def _download(client, h, r):
    d = client.get(r.json()["url"], headers=h)
    assert d.status_code == 200
    return d.content


def _norm(t):
    return re.sub(r"[^a-z ]", "", t.lower())


def test_status_reports_both_engines_local(client, auth_headers, engines):
    caps = client.get("/api/multimodal/capabilities", headers=auth_headers[0]).json()
    assert caps["local_speech_to_text"]["available"] and caps["local_text_to_speech"]["available"]
    assert caps["audio_transcription"]["provider"] == "local-whisper" and caps["text_to_speech"]["provider"] == "local-piper"
    assert "en-us-lessac-low" in caps["local_text_to_speech"]["voices"]


def test_real_round_trip_speech_then_transcription(client, conv, engines):
    h, cid = conv
    sentence = "Please check the database logs for errors from yesterday."
    r = _speak(client, h, cid, sentence)
    assert r.status_code == 200, r.text
    assert r.json()["provider"] == "local-piper" and r.json()["content_type"] == "audio/wav"
    wav = _download(client, h, r)
    with wave.open(io.BytesIO(wav)) as w:                       # a genuine, playable WAV with real audio length
        assert w.getnchannels() == 1 and w.getframerate() == 16000 and w.getnframes() / 16000 > 2.0
    t = client.post("/api/multimodal/transcribe", headers=h, data={"conversation_id": cid},
                    files={"file": ("a.wav", wav, "audio/wav")})
    assert t.status_code == 200, t.text
    body = t.json()
    assert body["provider"] == "local-whisper" and body["mode"] == "local"
    spoken, heard = set(_norm(sentence).split()), set(_norm(body["transcript"]).split())
    assert len(spoken & heard) / len(spoken) >= 0.8, body["transcript"]


def test_browser_style_webm_opus_is_decoded_via_ffmpeg(client, conv, engines):
    if not __import__("shutil").which("ffmpeg"):
        pytest.skip("BLOCKED: ffmpeg not installed")
    h, cid = conv
    wav = _download(client, h, _speak(client, h, cid, "Open the incident dashboard now."))
    webm = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "wav", "-i", "pipe:0", "-c:a", "libopus", "-f", "webm", "pipe:1"],
                          input=wav, capture_output=True, check=True).stdout
    t = client.post("/api/multimodal/transcribe", headers=h, data={"conversation_id": cid},
                    files={"file": ("rec.webm", webm, "audio/webm")})
    assert t.status_code == 200, t.text
    heard = _norm(t.json()["transcript"])
    assert "incident" in heard and "dashboard" in heard, heard


def test_silence_is_reported_not_hallucinated_into_a_message(client, conv, engines):
    h, cid = conv
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(b"\x00\x00" * 16000 * 2)
    t = client.post("/api/multimodal/transcribe", headers=h, data={"conversation_id": cid},
                    files={"file": ("s.wav", buf.getvalue(), "audio/wav")})
    # Whisper may emit nothing (422) or a short filler token; either is acceptable, a crash is not.
    assert t.status_code in (200, 422), t.text
    if t.status_code == 200:
        assert len(t.json()["transcript"]) < 40


def test_hostile_and_malformed_input_is_rejected_cleanly(client, conv, engines):
    h, cid = conv
    post = lambda name, data, mime: client.post("/api/multimodal/transcribe", headers=h, data={"conversation_id": cid},
                                                files={"file": (name, data, mime)})
    assert post("a.wav", b"RIFF" + b"\x00" * 40, "audio/wav").status_code == 415            # malformed WAV
    assert post("a.webm", b"#EXTM3U\nfile:///etc/passwd\n", "audio/webm").status_code == 415  # spoofed type
    assert post("a.png", b"\x89PNG", "image/png").status_code == 415
    assert post("a.wav", b"", "audio/wav").status_code == 413
    # 61 s of real WAV is over the 60 s cap
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(b"\x00\x00" * 8000 * 61)
    assert post("long.wav", buf.getvalue(), "audio/wav").status_code == 413


def test_ffmpeg_cannot_be_made_to_read_local_files_or_urls():
    """Even if a hostile playlist slipped past the signature check, protocol_whitelist=pipe blocks file/http."""
    for payload in (b"#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\nfile:///etc/passwd\n#EXT-X-ENDLIST\n",
                    b"ffconcat version 1.0\nfile '/etc/passwd'\n"):
        with pytest.raises(lv.LocalVoiceError) as ei:
            lv._ffmpeg_to_float32(payload, "audio/ogg")
        assert ei.value.status in (415, 503)


def test_tts_input_validation(client, conv, engines):
    h, cid = conv
    for bad in ({"voice": "../../etc/passwd"}, {"voice": "nope-voice"}, {"voice": "a b"}, {"speed": "0.1"}, {"speed": "9"}):
        r = _speak(client, h, cid, "hello there", engine="local", **bad)
        assert r.status_code == 422, (bad, r.status_code, r.text)
    assert _speak(client, h, cid, "x" * (settings.local_tts_max_chars + 1), engine="local").status_code == 422
    assert _speak(client, h, cid, "   ", engine="local").status_code == 422


def test_shell_metacharacters_in_text_are_just_text(client, conv, engines, tmp_path):
    h, cid = conv
    marker = tmp_path / "pwned"
    r = _speak(client, h, cid, f"hello; touch {marker}; $(touch {marker}) `touch {marker}` && echo done")
    assert r.status_code == 200, r.text
    assert not marker.exists()


def test_audit_records_sizes_not_content(client, conv, engines, db_session):
    from app.models import AuditLog
    h, cid = conv
    secret = "the launch code is swordfish seven"
    r = _speak(client, h, cid, secret)
    assert r.status_code == 200
    db_session.expire_all()
    rows = db_session.query(AuditLog).filter(AuditLog.entity_type == "multimodal", AuditLog.action == "multimodal.audio.speech").all()
    assert rows and all("swordfish" not in str(x.details) for x in rows)
    assert rows[-1].details["provider"] == "local-piper"


def test_another_user_cannot_download_my_speech_file(client, conv, engines):
    h, cid = conv
    r = _speak(client, h, cid, "private words")
    from app.rate_limit import limiter
    limiter.reset()
    u = "other" + uuid.uuid4().hex[:8]
    t = client.post("/api/auth/register", json={"username": u, "email": u + "@example.com", "password": "TestPass123"}).json()["access_token"]
    assert client.get(r.json()["url"], headers={"Authorization": "Bearer " + t}).status_code == 404


# ---- behaviour that needs no engine at all -------------------------------------------------------------

def test_engine_local_without_install_is_a_clear_503_not_a_fake_result(client, conv, monkeypatch):
    monkeypatch.setattr(settings, "local_stt_model_dir", "/nonexistent/model")
    monkeypatch.setattr(settings, "local_tts_piper_binary", "/nonexistent/piper")
    lv.reset_for_tests()
    h, cid = conv
    r = client.post("/api/multimodal/transcribe", headers=h, data={"conversation_id": cid, "engine": "local"},
                    files={"file": ("a.wav", b"RIFF" + b"\x00" * 60, "audio/wav")})
    assert r.status_code in (415, 503)
    s = _speak(client, h, cid, "hello", engine="local")
    assert s.status_code == 503 and "unavailable" in s.json()["detail"].lower()
    caps = client.get("/api/multimodal/capabilities", headers=h).json()
    assert caps["local_text_to_speech"]["available"] is False


def test_auto_mode_without_local_engine_or_key_stays_fail_closed(client, conv, monkeypatch):
    monkeypatch.setattr(settings, "local_stt_model_dir", "/nonexistent/model")
    lv.reset_for_tests()
    h, cid = conv
    r = client.post("/api/multimodal/transcribe", headers=h, data={"conversation_id": cid},
                    files={"file": ("a.wav", b"RIFF" + b"\x00" * 60, "audio/wav")})
    assert r.status_code == 503 and "local Whisper" in r.json()["detail"]


def test_disabled_flag_turns_engines_off(monkeypatch):
    monkeypatch.setattr(settings, "local_voice_enabled", False)
    assert not lv.stt_status().available and not lv.tts_status().available


# ---- regression: browser MediaRecorder WebM has no duration header (needs ffmpeg only, no voice engine) ----

def _tone_webm(seconds):
    import shutil
    if not shutil.which("ffmpeg"):
        pytest.skip("BLOCKED: ffmpeg not installed")
    return subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
                           "-c:a", "libopus", "-f", "webm", "pipe:1"], capture_output=True, check=True).stdout


def test_webm_without_duration_header_is_measured_not_rejected():
    from app.services.multimodal import AudioInspectionError, inspect_audio_duration
    raw = _tone_webm(3)
    d = inspect_audio_duration(raw, "audio/webm", 60)
    assert 2.5 < d < 3.6
    with pytest.raises(AudioInspectionError) as ei:
        inspect_audio_duration(_tone_webm(5), "audio/webm", 2)
    assert ei.value.status_code == 413
