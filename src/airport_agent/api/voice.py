"""Voice in and out. Keys stay on the server; the browser only ever talks to this API.

Speech-to-text: OpenAI `POST /v1/audio/transcriptions` (multipart: file, model), model
`gpt-4o-mini-transcribe`. Docs:
https://developers.openai.com/api/reference/resources/audio/subresources/transcriptions/methods/create

Text-to-speech: ElevenLabs `POST /v1/text-to-speech/{voice_id}` with the `xi-api-key` header,
model `eleven_flash_v2_5` (low latency), MP3 output. Docs:
https://elevenlabs.io/docs/api-reference/text-to-speech/convert and https://elevenlabs.io/docs/models
"""

from __future__ import annotations

import logging

import httpx

from airport_agent.api.settings import Settings

logger = logging.getLogger(__name__)

OPENAI_TRANSCRIBE_URL = "https://api.openai.com/v1/audio/transcriptions"
TRANSCRIBE_MODEL = "gpt-4o-mini-transcribe"
ELEVENLABS_TTS_URL = "https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
TTS_MODEL = "eleven_flash_v2_5"
TTS_OUTPUT_FORMAT = "mp3_44100_128"

MAX_AUDIO_BYTES = 10 * 1024 * 1024  # about 10 minutes of Opus; OpenAI accepts up to 25 MB
MAX_SPEAK_CHARS = 2_500
TIMEOUT = httpx.Timeout(30.0, connect=5.0)

# Browser recorders send WebM/Opus (Chrome, Firefox) or MP4/AAC (Safari). OpenAI needs a
# filename with a matching extension.
AUDIO_EXTENSIONS = {
    "audio/webm": "webm",
    "video/webm": "webm",
    "audio/ogg": "ogg",
    "audio/mp4": "mp4",
    "audio/x-m4a": "m4a",
    "audio/m4a": "m4a",
    "audio/mpeg": "mp3",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/flac": "flac",
}


class VoiceError(Exception):
    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def audio_extension(content_type: str | None) -> str:
    base = (content_type or "").split(";")[0].strip().lower()
    ext = AUDIO_EXTENSIONS.get(base)
    if ext is None:
        raise VoiceError(415, "Unsupported audio format; send WebM, Ogg, MP4, MP3 or WAV.")
    return ext


async def transcribe(settings: Settings, audio: bytes, content_type: str | None) -> str:
    if settings.openai_api_key is None:
        raise VoiceError(501, "Speech-to-text is not configured on this server.")
    ext = audio_extension(content_type)
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            response = await client.post(
                OPENAI_TRANSCRIBE_URL,
                headers={"Authorization": f"Bearer {settings.openai_api_key}"},
                files={"file": (f"speech.{ext}", audio, (content_type or "").split(";")[0])},
                data={"model": TRANSCRIBE_MODEL, "response_format": "json"},
            )
    except httpx.HTTPError as exc:
        logger.warning("transcription request failed: %s", type(exc).__name__)
        raise VoiceError(502, "Speech-to-text is unavailable; please type instead.") from exc
    if response.status_code != 200:
        logger.warning("transcription returned HTTP %d", response.status_code)
        raise VoiceError(502, "Speech-to-text failed; please type instead.")
    text = response.json().get("text")
    return text.strip() if isinstance(text, str) else ""


async def synthesize(settings: Settings, text: str) -> bytes:
    if settings.elevenlabs_api_key is None or settings.elevenlabs_voice_id is None:
        raise VoiceError(501, "Text-to-speech is not configured on this server.")
    url = ELEVENLABS_TTS_URL.format(voice_id=settings.elevenlabs_voice_id)
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            response = await client.post(
                url,
                params={"output_format": TTS_OUTPUT_FORMAT},
                headers={"xi-api-key": settings.elevenlabs_api_key, "Accept": "audio/mpeg"},
                json={"text": text, "model_id": TTS_MODEL},
            )
    except httpx.HTTPError as exc:
        logger.warning("speech request failed: %s", type(exc).__name__)
        raise VoiceError(502, "Text-to-speech is unavailable.") from exc
    if response.status_code != 200:
        logger.warning("speech returned HTTP %d", response.status_code)
        raise VoiceError(502, "Text-to-speech failed.")
    return response.content
