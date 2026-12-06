"""Server settings, read from environment variables once when the app is created."""

from __future__ import annotations

import os
from dataclasses import dataclass

DEFAULT_RATE_LIMIT_PER_MINUTE = 20


def _env(name: str) -> str | None:
    value = os.environ.get(name, "").strip()
    return value or None


@dataclass(frozen=True)
class Settings:
    """Everything the API reads from the environment. Keys never leave the server."""

    openai_api_key: str | None = None
    elevenlabs_api_key: str | None = None
    elevenlabs_voice_id: str | None = None
    access_code: str | None = None
    rate_limit_per_minute: int = DEFAULT_RATE_LIMIT_PER_MINUTE

    @property
    def can_transcribe(self) -> bool:
        return self.openai_api_key is not None

    @property
    def can_speak(self) -> bool:
        return self.elevenlabs_api_key is not None and self.elevenlabs_voice_id is not None

    @classmethod
    def from_env(cls) -> Settings:
        limit = _env("RATE_LIMIT_PER_MINUTE")
        return cls(
            openai_api_key=_env("OPENAI_API_KEY"),
            elevenlabs_api_key=_env("ELEVENLABS_API_KEY"),
            elevenlabs_voice_id=_env("ELEVENLABS_VOICE_ID"),
            access_code=_env("APP_ACCESS_CODE"),
            rate_limit_per_minute=int(limit) if limit else DEFAULT_RATE_LIMIT_PER_MINUTE,
        )
