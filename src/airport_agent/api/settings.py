"""Server settings, read from environment variables once when the app is created."""

from __future__ import annotations

import os
from dataclasses import dataclass

from airport_agent.config import threads_db

DEFAULT_RATE_LIMIT_PER_MINUTE = 20
# Voice calls a paid API on every request, so it has its own, tighter limits. The defaults let one
# reviewer use voice freely for a demo while capping a day's spend: 20,000 characters is about
# ten whole answers read aloud, at most USD 0.80 a day with Eleven v4 Turbo.
DEFAULT_VOICE_PER_MINUTE = 6
DEFAULT_SPEAK_CHARS_PER_DAY = 20_000
DEFAULT_TRANSCRIPTIONS_PER_DAY = 200


def _env(name: str) -> str | None:
    value = os.environ.get(name, "").strip()
    return value or None


def _env_int(name: str, default: int) -> int:
    value = _env(name)
    return int(value) if value else default


@dataclass(frozen=True)
class Settings:
    """Everything the API reads from the environment. Keys never leave the server."""

    openai_api_key: str | None = None
    elevenlabs_api_key: str | None = None
    elevenlabs_voice_id: str | None = None
    access_code: str | None = None
    reviewer_access_code: str | None = None  # a second code for reviewers, revocable on its own
    rate_limit_per_minute: int = DEFAULT_RATE_LIMIT_PER_MINUTE
    voice_per_minute: int = DEFAULT_VOICE_PER_MINUTE
    speak_chars_per_day: int = DEFAULT_SPEAK_CHARS_PER_DAY
    transcriptions_per_day: int = DEFAULT_TRANSCRIPTIONS_PER_DAY
    # SQLite file for conversation threads; ":memory:" (the default, as in tests) keeps none.
    threads_db: str = ":memory:"
    # DynamoDB table for threads instead, on hosts with no persistent disk (THREADS_TABLE).
    threads_table: str | None = None
    # Behind a load balancer: rate-limit by the X-Forwarded-For address it adds (TRUST_PROXY).
    trust_proxy: bool = False

    @property
    def can_transcribe(self) -> bool:
        return self.openai_api_key is not None

    @property
    def can_speak(self) -> bool:
        return self.elevenlabs_api_key is not None and self.elevenlabs_voice_id is not None

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            openai_api_key=_env("OPENAI_API_KEY"),
            elevenlabs_api_key=_env("ELEVENLABS_API_KEY"),
            elevenlabs_voice_id=_env("ELEVENLABS_VOICE_ID"),
            access_code=_env("APP_ACCESS_CODE"),
            reviewer_access_code=_env("REVIEWER_ACCESS_CODE"),
            rate_limit_per_minute=_env_int("RATE_LIMIT_PER_MINUTE", DEFAULT_RATE_LIMIT_PER_MINUTE),
            voice_per_minute=_env_int("VOICE_RATE_LIMIT_PER_MINUTE", DEFAULT_VOICE_PER_MINUTE),
            speak_chars_per_day=_env_int("VOICE_DAILY_CHARS", DEFAULT_SPEAK_CHARS_PER_DAY),
            transcriptions_per_day=_env_int(
                "VOICE_DAILY_TRANSCRIPTIONS", DEFAULT_TRANSCRIPTIONS_PER_DAY
            ),
            threads_db=str(threads_db()),
            threads_table=_env("THREADS_TABLE"),
            trust_proxy=(_env("TRUST_PROXY") or "").lower() in ("1", "true", "yes"),
        )
