"""Small injectable REST adapter for OpenAI multimodal APIs.

The adapter accepts an httpx transport so tests can use a fake provider without
network access. It never includes response bodies, credentials or URLs in errors.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass

import httpx

from app.config import settings


@dataclass
class MultimodalProviderError(Exception):
    status_code: int
    operation: str

    def __str__(self) -> str:
        return f"Multimodal provider failed during {self.operation} (HTTP {self.status_code})."


class OpenAIMultimodalProvider:
    name = "openai"
    transport: httpx.AsyncBaseTransport | None = None

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None):
        self.transport = transport

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=settings.multimodal_openai_base_url.rstrip("/"),
                                 timeout=httpx.Timeout(180.0, connect=10.0), transport=self.transport)

    @staticmethod
    def _headers(api_key: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {api_key}"}

    async def health(self, *, api_key: str) -> bool:
        async with self._client() as client:
            response = await client.get("/models", headers=self._headers(api_key))
        return response.status_code == 200

    async def transcribe(self, *, api_key: str, model: str, filename: str, mime: str, audio: bytes) -> str:
        async with self._client() as client:
            response = await client.post("/audio/transcriptions", headers=self._headers(api_key),
                                         data={"model": model}, files={"file": (filename, audio, mime)})
        if response.status_code >= 400:
            raise MultimodalProviderError(response.status_code, "transcription")
        try:
            transcript = response.json().get("text")
        except (ValueError, AttributeError):
            transcript = None
        if not isinstance(transcript, str) or not transcript.strip():
            raise ValueError("The transcription provider returned an empty or invalid transcript.")
        return transcript

    async def speech(self, *, api_key: str, model: str, text: str, voice: str, speed: float) -> bytes:
        async with self._client() as client:
            response = await client.post("/audio/speech", headers=self._headers(api_key),
                json={"model": model, "input": text, "voice": voice, "speed": speed, "response_format": "mp3"})
        if response.status_code >= 400:
            raise MultimodalProviderError(response.status_code, "speech generation")
        return response.content

    async def generate_image(self, *, api_key: str, model: str, prompt: str) -> bytes:
        async with self._client() as client:
            response = await client.post("/images/generations", headers=self._headers(api_key),
                json={"model": model, "prompt": prompt, "size": "1024x1024", "n": 1})
        if response.status_code >= 400:
            raise MultimodalProviderError(response.status_code, "image generation")
        try:
            encoded = response.json()["data"][0]["b64_json"]
            return base64.b64decode(encoded, validate=True)
        except (ValueError, KeyError, IndexError, TypeError):
            raise ValueError("The image provider returned an invalid image payload.") from None


OPENAI_MULTIMODAL = OpenAIMultimodalProvider()
