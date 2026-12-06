"""Voice in and out. Keys stay on the server; the browser only ever talks to this API.

Speech-to-text: OpenAI `POST /v1/audio/transcriptions` (multipart: file, model), model
`gpt-transcribe`, which replaces the gpt-4o transcribe family (deprecated, shutting down
2027-02-26). Docs: https://developers.openai.com/api/docs/models/gpt-transcribe and
https://developers.openai.com/api/reference/resources/audio/subresources/transcriptions/methods/create

Text-to-speech: ElevenLabs `POST /v1/text-to-speech/{voice_id}` with the `xi-api-key` header,
model `eleven_v4_turbo` (real-time, about 100 ms median), MP3 output. Docs:
https://elevenlabs.io/docs/api-reference/text-to-speech/convert and https://elevenlabs.io/docs/models
"""

from __future__ import annotations

import hashlib
import logging
import threading
from collections import OrderedDict
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx

from airport_agent.api.settings import Settings

logger = logging.getLogger(__name__)

OPENAI_TRANSCRIBE_URL = "https://api.openai.com/v1/audio/transcriptions"
TRANSCRIBE_MODEL = "gpt-transcribe"
ELEVENLABS_TTS_URL = "https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
TTS_MODEL = "eleven_v4_turbo"
TTS_OUTPUT_FORMAT = "mp3_44100_128"

MAX_AUDIO_BYTES = 10 * 1024 * 1024  # about 10 minutes of Opus; OpenAI accepts up to 25 MB
# The UI speaks a short summary (about 600 characters), not the whole answer with its tables.
MAX_SPEAK_CHARS = 1_000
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
    """`sent` is False only when the request never reached the provider (a local check or a
    failed connection), so it cannot have been billed and its budget can be given back."""

    def __init__(self, status_code: int, message: str, *, sent: bool = True) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message
        self.sent = sent


def audio_extension(content_type: str | None) -> str:
    base = (content_type or "").split(";")[0].strip().lower()
    ext = AUDIO_EXTENSIONS.get(base)
    if ext is None:
        raise VoiceError(
            415, "Unsupported audio format; send WebM, Ogg, MP4, MP3 or WAV.", sent=False
        )
    return ext


async def transcribe(settings: Settings, audio: bytes, content_type: str | None) -> str:
    if settings.openai_api_key is None:
        raise VoiceError(501, "Speech-to-text is not configured on this server.", sent=False)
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
        raise VoiceError(
            502,
            "Speech-to-text is unavailable; please type instead.",
            sent=not isinstance(exc, httpx.ConnectError | httpx.ConnectTimeout),
        ) from exc
    if response.status_code != 200:
        logger.warning("transcription returned HTTP %d", response.status_code)
        raise VoiceError(502, "Speech-to-text failed; please type instead.")
    text = response.json().get("text")
    return text.strip() if isinstance(text, str) else ""


async def synthesize(settings: Settings, text: str) -> bytes:
    if settings.elevenlabs_api_key is None or settings.elevenlabs_voice_id is None:
        raise VoiceError(501, "Text-to-speech is not configured on this server.", sent=False)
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
        raise VoiceError(
            502,
            "Text-to-speech is unavailable.",
            sent=not isinstance(exc, httpx.ConnectError | httpx.ConnectTimeout),
        ) from exc
    if response.status_code != 200:
        logger.warning("speech returned HTTP %d", response.status_code)
        raise VoiceError(502, "Text-to-speech failed.")
    return response.content


class DailyBudget:
    """A shared allowance (characters of speech, or transcriptions) that resets at midnight UTC.
    It caps what one demo deployment can spend on a paid voice API in a day, whoever calls it.
    Thread-safe; state is per process, like the rate limits."""

    def __init__(self, limit: int, clock: Callable[[], datetime] | None = None) -> None:
        self.limit = limit
        self._clock = clock or (lambda: datetime.now(UTC))
        self._day = self._clock().date()
        self._used = 0
        self._lock = threading.Lock()

    def _roll(self) -> None:
        today = self._clock().date()
        if today != self._day:
            self._day, self._used = today, 0

    def spend(self, amount: int) -> bool:
        """Reserve `amount`. False, and nothing reserved, if it would go over today's limit."""
        if self.limit <= 0:
            return True
        with self._lock:
            self._roll()
            if self._used + amount > self.limit:
                return False
            self._used += amount
            return True

    def refund(self, amount: int) -> None:
        """Give back a reservation for a request that never reached the provider."""
        with self._lock:
            self._roll()
            self._used = max(0, self._used - amount)

    def seconds_to_reset(self) -> int:
        now = self._clock()
        midnight = datetime.combine(now.date() + timedelta(days=1), datetime.min.time(), UTC)
        return max(1, int((midnight - now).total_seconds()))


class SpeechCache:
    """Recent audio by text, so replaying an answer or a repeated question costs nothing.
    Bounded by entry count; an entry is at most about 1 MB (MAX_SPEAK_CHARS of MP3)."""

    def __init__(self, max_entries: int = 32) -> None:
        self._items: OrderedDict[str, bytes] = OrderedDict()
        self._max = max_entries
        self._lock = threading.Lock()

    @staticmethod
    def key(text: str) -> str:
        return hashlib.sha256(text.encode()).hexdigest()

    def get(self, text: str) -> bytes | None:
        with self._lock:
            audio = self._items.get(self.key(text))
            if audio is not None:
                self._items.move_to_end(self.key(text))
            return audio

    def put(self, text: str, audio: bytes) -> None:
        if self._max <= 0:
            return
        with self._lock:
            self._items[self.key(text)] = audio
            self._items.move_to_end(self.key(text))
            while len(self._items) > self._max:
                self._items.popitem(last=False)
