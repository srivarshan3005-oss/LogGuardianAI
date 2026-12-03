"""Local, offline speech engines. No network, no paid API, no cloud.

STT  Whisper (ONNX export, e.g. tiny.en) executed by sherpa-onnx.
TTS  Piper (fixed binary + vetted voice files).

Security notes
* Audio is decoded from memory.  WAV is parsed with the stdlib; every other container goes through ffmpeg reading
  stdin with an explicit input format and ``-protocol_whitelist pipe`` so a crafted file cannot make ffmpeg open
  files or URLs.  Output length is capped with ``-t``.
* Piper is started without a shell, with a scrubbed environment, a fixed model path chosen from a directory
  listing (a client only ever supplies a voice *name*, validated against that listing) and a hard timeout.
* Transcripts and text are never logged.
"""
from __future__ import annotations

import io
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import wave
from dataclasses import dataclass
from pathlib import Path

from app.config import settings
from app.services import winproc

logger = logging.getLogger("logguardian.local_voice")

TARGET_RATE = 16000
VOICE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_FFMPEG_INPUT_FORMAT = {"audio/webm": "matroska,webm", "audio/ogg": "ogg", "audio/mpeg": "mp3", "audio/mp4": "mov,mp4,m4a,3gp,3g2,mj2",
                        "audio/m4a": "mov,mp4,m4a,3gp,3g2,mj2", "audio/flac": "flac"}


class LocalVoiceError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


@dataclass
class EngineStatus:
    available: bool
    engine: str
    detail: str
    extra: dict | None = None

    def to_dict(self) -> dict:
        d = {"available": self.available, "engine": self.engine, "detail": self.detail, "mode": "local, offline"}
        if self.extra:
            d.update(self.extra)
        return d


# ------------------------------------------------------------------ STT

_stt_lock = threading.Lock()
_stt_cache: dict = {}


def _stt_files(model_dir: Path) -> tuple[Path, Path, Path] | None:
    """Locate encoder/decoder/tokens in a sherpa-onnx Whisper directory (prefers int8)."""
    if not model_dir.is_dir():
        return None
    def pick(kind: str) -> Path | None:
        c = sorted(model_dir.glob(f"*-{kind}.int8.onnx")) or sorted(model_dir.glob(f"*-{kind}.onnx"))
        return c[0] if c else None
    enc, dec = pick("encoder"), pick("decoder")
    toks = sorted(model_dir.glob("*-tokens.txt"))
    if enc and dec and toks:
        return enc, dec, toks[0]
    return None


def stt_status() -> EngineStatus:
    if not settings.local_voice_enabled:
        return EngineStatus(False, "whisper", "Local voice is disabled (LOCAL_VOICE_ENABLED=false).")
    try:
        import sherpa_onnx  # noqa: F401
    except ImportError:
        return EngineStatus(False, "whisper", "sherpa-onnx is not installed (pip install -r requirements-voice.txt).")
    files = _stt_files(Path(settings.local_stt_model_dir))
    if not files:
        return EngineStatus(False, "whisper", "Whisper model files not found (run: python scripts/install_local_voice.py).")
    return EngineStatus(True, "whisper", f"Whisper model '{files[0].name.split('-')[0]}' via sherpa-onnx.",
                        {"language": settings.local_stt_language})


def _recognizer():
    with _stt_lock:
        rec = _stt_cache.get("rec")
        if rec is None:
            import sherpa_onnx
            enc, dec, toks = _stt_files(Path(settings.local_stt_model_dir))  # type: ignore[misc]
            rec = sherpa_onnx.OfflineRecognizer.from_whisper(
                encoder=str(enc), decoder=str(dec), tokens=str(toks), language=settings.local_stt_language,
                task="transcribe", num_threads=max(1, settings.local_stt_threads))
            _stt_cache["rec"] = rec
        return rec


def reset_for_tests() -> None:
    with _stt_lock:
        _stt_cache.clear()


def _wav_to_float32(raw: bytes):
    import numpy as np
    try:
        with wave.open(io.BytesIO(raw), "rb") as w:
            ch, width, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
            if width != 2 or ch not in (1, 2) or rate < 8000 or rate > 192000:
                raise LocalVoiceError(415, "WAV must be 16-bit PCM, mono or stereo, 8-192 kHz.")
            if n / float(rate) > settings.multimodal_max_audio_seconds + 1:
                raise LocalVoiceError(413, f"Audio exceeds the {settings.multimodal_max_audio_seconds}-second limit.")
            data = w.readframes(n)
    except (wave.Error, EOFError, ZeroDivisionError):
        raise LocalVoiceError(415, "The WAV audio file is malformed.") from None
    a = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0
    if ch == 2:
        a = a.reshape(-1, 2).mean(axis=1)
    if rate != TARGET_RATE and len(a):
        t_new = int(round(len(a) * TARGET_RATE / rate))
        a = np.interp(np.linspace(0, len(a) - 1, t_new), np.arange(len(a)), a).astype(np.float32)
    return a


def _ffmpeg_to_float32(raw: bytes, mime: str):
    import numpy as np
    ffmpeg = shutil.which("ffmpeg")
    fmt = _FFMPEG_INPUT_FORMAT.get(mime)
    if not ffmpeg or not fmt:
        raise LocalVoiceError(503, "FFmpeg is required to decode this audio format; install FFmpeg or send WAV.")
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-protocol_whitelist", "pipe", "-f", fmt, "-i", "pipe:0",
           "-vn", "-sn", "-dn", "-t", str(settings.multimodal_max_audio_seconds), "-ac", "1", "-ar", str(TARGET_RATE),
           "-f", "s16le", "pipe:1"]
    try:
        r = subprocess.run(cmd, input=raw, capture_output=True, timeout=settings.local_voice_timeout_seconds, check=False,
                           env=winproc.minimal_env({"PATH": os.environ.get("PATH", "/usr/bin:/bin")}))
    except subprocess.TimeoutExpired:
        raise LocalVoiceError(408, "Audio decoding timed out.") from None
    if r.returncode != 0 or not r.stdout:
        raise LocalVoiceError(415, "The audio could not be decoded.")
    return np.frombuffer(r.stdout, dtype="<i2").astype(np.float32) / 32768.0


def transcribe(raw: bytes, mime: str) -> str:
    st = stt_status()
    if not st.available:
        raise LocalVoiceError(503, "Local speech-to-text is unavailable: " + st.detail)
    samples = _wav_to_float32(raw) if mime in ("audio/wav", "audio/x-wav") else _ffmpeg_to_float32(raw, mime)
    if len(samples) < TARGET_RATE // 10:
        raise LocalVoiceError(422, "The recording is too short to transcribe.")
    try:
        rec = _recognizer()
        with _stt_lock:                       # the recogniser is not documented as thread-safe: serialise decoding
            s = rec.create_stream()
            s.accept_waveform(TARGET_RATE, samples)
            rec.decode_stream(s)
            text = (s.result.text or "").strip()
    except LocalVoiceError:
        raise
    except Exception:
        logger.exception("local STT failed")
        raise LocalVoiceError(500, "Local transcription failed.") from None
    if not text:
        raise LocalVoiceError(422, "No speech was detected in the recording.")
    return text


# ------------------------------------------------------------------ TTS

def _voices() -> dict[str, tuple[Path, int]]:
    """name -> (model path, sample rate) for every voice with a model AND a readable config."""
    d = Path(settings.local_tts_voices_dir)
    out: dict[str, tuple[Path, int]] = {}
    if not d.is_dir():
        return out
    for model in sorted(d.glob("*.onnx")):
        name, cfg = model.name[:-5], Path(str(model) + ".json")
        if not VOICE_NAME_RE.match(name) or not cfg.is_file():
            continue
        try:
            rate = int(json.loads(cfg.read_text("utf-8"))["audio"]["sample_rate"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if 8000 <= rate <= 48000:
            out[name] = (model, rate)
    return out


def _piper() -> Path | None:
    return winproc.resolve_executable(settings.local_tts_piper_binary)


def tts_status() -> EngineStatus:
    if not settings.local_voice_enabled:
        return EngineStatus(False, "piper", "Local voice is disabled (LOCAL_VOICE_ENABLED=false).")
    if not _piper():
        return EngineStatus(False, "piper", "Piper binary not found (run: python scripts/install_local_voice.py).")
    voices = sorted(_voices())
    if not voices:
        return EngineStatus(False, "piper", "No Piper voice found (run: python scripts/install_local_voice.py).")
    return EngineStatus(True, "piper", f"{len(voices)} Piper voice(s).", {"voices": voices, "default_voice": default_voice()})


def default_voice() -> str | None:
    v = _voices()
    if settings.local_tts_default_voice in v:
        return settings.local_tts_default_voice
    return next(iter(v), None)


def is_local_voice(name: str) -> bool:
    return bool(VOICE_NAME_RE.match(name or "")) and name in _voices()


def synthesize(text: str, voice: str | None = None, speed: float = 1.0) -> bytes:
    st = tts_status()
    if not st.available:
        raise LocalVoiceError(503, "Local text-to-speech is unavailable: " + st.detail)
    text = " ".join((text or "").split())
    if not text or len(text) > settings.local_tts_max_chars:
        raise LocalVoiceError(422, f"Text must be 1-{settings.local_tts_max_chars} characters.")
    voices = _voices()
    name = voice or default_voice()
    if name not in voices:
        raise LocalVoiceError(422, "Unknown local voice.")
    if not 0.5 <= speed <= 2.0:
        raise LocalVoiceError(422, "Speed must be between 0.5 and 2.0 for local voices.")
    model, rate = voices[name]
    binary = _piper()
    assert binary is not None
    cmd = [str(binary), "--model", str(model), "--output-raw", "--length_scale", f"{1.0 / speed:.3f}", "--quiet"]
    try:
        r = subprocess.run(cmd, input=(text + "\n").encode("utf-8"), capture_output=True, cwd=str(binary.parent),
                           timeout=settings.local_voice_timeout_seconds, check=False,
                           env=winproc.minimal_env({"PATH": "/usr/bin:/bin", "LD_LIBRARY_PATH": str(binary.parent)},
                                                   prepend_path=binary.parent))
    except subprocess.TimeoutExpired:
        raise LocalVoiceError(408, "Speech synthesis timed out.") from None
    if r.returncode != 0 or not r.stdout:
        logger.warning("piper exited with %s", r.returncode)
        raise LocalVoiceError(500, "Local speech synthesis failed.")
    if len(r.stdout) > settings.multimodal_max_generated_bytes:
        raise LocalVoiceError(413, "Generated speech exceeds the output limit.")
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(r.stdout)
    return out.getvalue()
