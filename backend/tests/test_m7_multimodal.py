"""Milestone 7 deterministic tests; external provider calls are covered by explicit opt-in checks."""
import json

import pytest

from app.services.multimodal import render_file, safe_filename, vision_capability


def test_vision_capability_is_conservative_and_model_specific():
    assert vision_capability("openai", "gpt-4o") is True
    assert vision_capability("openai", "gpt-4.1-mini") is True
    assert vision_capability("claude", "claude-3-7-sonnet") is True
    assert vision_capability("gemini", "gemini-2.5-pro") is True
    assert vision_capability("ollama", "llama3.2") is False
    assert vision_capability("openai_compatible", "vision-model") is False
    assert vision_capability("openai", "unknown-model") is False


def test_safe_filename_removes_path_and_control_characters():
    assert safe_filename("../../my report?.csv", "csv") == "my_report.csv"
    assert safe_filename("", "txt") == "export.txt"


@pytest.mark.parametrize("fmt, expected", [
    ("txt", b"hello"), ("md", b"# hello"), ("json", b"{"),
    ("csv", b"\xef\xbb\xbfa,b"), ("pdf", b"%PDF"), ("docx", b"PK"),
    ("xlsx", b"PK"), ("pptx", b"PK"),
])
def test_real_file_serializers(fmt, expected):
    content = '{"x": 1}' if fmt == "json" else ("a,b\n1,2" if fmt in {"csv", "xlsx"} else "# hello" if fmt == "md" else "hello")
    raw, mime, ext = render_file(fmt, content, "Unit test")
    assert raw.startswith(expected)
    assert len(raw) >= 5 and mime and ext == fmt


def test_json_export_rejects_invalid_json():
    with pytest.raises(ValueError):
        render_file("json", "not json")


def test_unsupported_export_format_rejected():
    with pytest.raises(ValueError, match="Unsupported"):
        render_file("exe", "payload")


def test_xlsx_export_keeps_user_values_literal_not_formulas():
    from io import BytesIO
    from openpyxl import load_workbook
    raw, _, _ = render_file("xlsx", "name,value\n=1+1,hello", "Literal test")
    workbook = load_workbook(BytesIO(raw), data_only=False)
    sheet = workbook.active
    assert sheet.cell(2, 1).value == "=1+1"
    assert sheet.cell(2, 1).data_type == "s"


def test_csv_export_neutralizes_formula_cells():
    raw, _, _ = render_file("csv", "name,value\n=1+1,hello", "CSV")
    assert b"'=1+1" in raw


def test_audio_duration_limit_is_enforced_for_real_wav():
    from io import BytesIO
    import wave
    from app.services.multimodal import AudioInspectionError, inspect_audio_duration
    output = BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(1000); audio.writeframes(b"\x00\x00" * 1000)
    assert inspect_audio_duration(output.getvalue(), "audio/wav", 60) == 1.0
    output = BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(1000); audio.writeframes(b"\x00\x00" * 61000)
    with pytest.raises(AudioInspectionError) as error:
        inspect_audio_duration(output.getvalue(), "audio/wav", 60)
    assert error.value.status_code == 413


def test_malformed_wav_is_rejected():
    from app.services.multimodal import AudioInspectionError, inspect_audio_duration
    with pytest.raises(AudioInspectionError) as error:
        inspect_audio_duration(b"RIFFbroken", "audio/wav", 60)
    assert error.value.status_code == 415


def test_openai_multimodal_provider_fake_transcription_and_auth():
    import asyncio
    import httpx
    from app.ai.multimodal.providers import OpenAIMultimodalProvider
    seen = {}
    def handler(request):
        seen["path"] = request.url.path
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = request.read()
        return httpx.Response(200, json={"text": "recognized phrase"})
    provider = OpenAIMultimodalProvider(httpx.MockTransport(handler))
    result = asyncio.run(provider.transcribe(api_key="test-secret", model="whisper-1", filename="sample.wav", mime="audio/wav", audio=b"RIFFfake"))
    assert result == "recognized phrase"
    assert seen["path"] == "/v1/audio/transcriptions" and seen["auth"] == "Bearer test-secret"
    assert b"whisper-1" in seen["body"] and b"RIFFfake" in seen["body"]


def test_openai_multimodal_provider_fake_tts_and_image_generation():
    import asyncio
    import base64
    import httpx
    from app.ai.multimodal.providers import OpenAIMultimodalProvider
    png = bytes.fromhex("89504e470d0a1a0a") + b"fake-png"
    calls = []
    def handler(request):
        calls.append((request.url.path, request.read()))
        if request.url.path.endswith("/audio/speech"):
            return httpx.Response(200, content=b"ID3fake-mp3")
        return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(png).decode()}]})
    provider = OpenAIMultimodalProvider(httpx.MockTransport(handler))
    audio = asyncio.run(provider.speech(api_key="secret", model="tts", text="hello", voice="alloy", speed=1))
    image = asyncio.run(provider.generate_image(api_key="secret", model="image-model", prompt="blue circle"))
    assert audio == b"ID3fake-mp3" and image == png
    assert [call[0] for call in calls] == ["/v1/audio/speech", "/v1/images/generations"]
    assert b"blue circle" in calls[1][1]


def test_openai_multimodal_provider_health_and_safe_error():
    import asyncio
    import httpx
    from app.ai.multimodal.providers import MultimodalProviderError, OpenAIMultimodalProvider
    healthy = OpenAIMultimodalProvider(httpx.MockTransport(lambda request: httpx.Response(200, json={"data": []})))
    unhealthy = OpenAIMultimodalProvider(httpx.MockTransport(lambda request: httpx.Response(401, json={"error": {"message": "secret details"}})))
    assert asyncio.run(healthy.health(api_key="secret")) is True
    with pytest.raises(MultimodalProviderError) as error:
        asyncio.run(unhealthy.transcribe(api_key="secret", model="whisper-1", filename="a.wav", mime="audio/wav", audio=b"x"))
    assert "secret details" not in str(error.value) and error.value.status_code == 401
