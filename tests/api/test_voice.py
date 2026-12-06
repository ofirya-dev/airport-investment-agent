from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx

from airport_agent.api import voice
from airport_agent.api.settings import Settings
from tests.api.conftest import MakeClient

AUDIO = {"audio": ("speech.webm", b"\x1aE\xdf\xa3fake-opus", "audio/webm;codecs=opus")}
STT = {"openai_api_key": "sk-test"}
TTS = {"elevenlabs_api_key": "el-test", "elevenlabs_voice_id": "voice123"}


@respx.mock
def test_transcribe_sends_audio_to_openai(make_client: MakeClient) -> None:
    route = respx.post(voice.OPENAI_TRANSCRIBE_URL).mock(
        return_value=httpx.Response(200, json={"text": " Unmet demand at SFO? "})
    )
    response = make_client(**STT).post("/api/voice/transcribe", files=AUDIO)
    assert response.status_code == 200
    assert response.json() == {"text": "Unmet demand at SFO?"}
    request = route.calls.last.request
    assert request.headers["authorization"] == "Bearer sk-test"
    body = request.content
    assert b'filename="speech.webm"' in body
    assert voice.TRANSCRIBE_MODEL.encode() in body


def test_transcribe_without_a_key_is_501(make_client: MakeClient) -> None:
    assert make_client().post("/api/voice/transcribe", files=AUDIO).status_code == 501


@pytest.mark.parametrize(
    ("files", "status"),
    [
        ({"audio": ("a.txt", b"hello", "text/plain")}, 415),
        ({"audio": ("a.webm", b"", "audio/webm")}, 422),
        ({"audio": ("a.webm", b"x" * (voice.MAX_AUDIO_BYTES + 1), "audio/webm")}, 413),
    ],
)
def test_transcribe_rejects_bad_audio(
    make_client: MakeClient, files: dict[str, tuple[str, bytes, str]], status: int
) -> None:
    assert make_client(**STT).post("/api/voice/transcribe", files=files).status_code == status


def test_transcribe_checks_content_length_before_parsing(make_client: MakeClient) -> None:
    client = make_client(**STT)
    huge = {"content-length": str(voice.MAX_AUDIO_BYTES * 2), "content-type": "multipart/form-data"}
    assert client.post("/api/voice/transcribe", headers=huge).status_code == 413


@respx.mock
def test_transcribe_upstream_failure_is_502_without_details(make_client: MakeClient) -> None:
    respx.post(voice.OPENAI_TRANSCRIBE_URL).mock(
        return_value=httpx.Response(401, json={"error": "invalid key sk-test"})
    )
    response = make_client(**STT).post("/api/voice/transcribe", files=AUDIO)
    assert response.status_code == 502
    assert "sk-test" not in response.text


@respx.mock
def test_transcribe_network_error_is_502(make_client: MakeClient) -> None:
    respx.post(voice.OPENAI_TRANSCRIBE_URL).mock(side_effect=httpx.ConnectTimeout("slow"))
    assert make_client(**STT).post("/api/voice/transcribe", files=AUDIO).status_code == 502


@respx.mock
def test_speak_returns_mp3_from_elevenlabs(make_client: MakeClient) -> None:
    url = voice.ELEVENLABS_TTS_URL.format(voice_id="voice123")
    route = respx.post(url).mock(return_value=httpx.Response(200, content=b"ID3mp3"))
    response = make_client(**TTS).post("/api/voice/speak", json={"text": "SFO runs full."})
    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/mpeg"
    assert response.content == b"ID3mp3"
    request = route.calls.last.request
    assert request.headers["xi-api-key"] == "el-test"
    assert request.url.params["output_format"] == voice.TTS_OUTPUT_FORMAT
    assert f'"model_id":"{voice.TTS_MODEL}"'.encode() in request.content.replace(b" ", b"")


def test_speak_without_configuration_is_501(make_client: MakeClient) -> None:
    client = make_client(elevenlabs_api_key="el-test")  # no voice id
    assert client.post("/api/voice/speak", json={"text": "hi"}).status_code == 501


def test_speak_caps_the_text(make_client: MakeClient) -> None:
    long = {"text": "x" * (voice.MAX_SPEAK_CHARS + 1)}
    assert make_client(**TTS).post("/api/voice/speak", json=long).status_code == 422


@respx.mock
def test_speak_upstream_errors_are_502(make_client: MakeClient) -> None:
    url = voice.ELEVENLABS_TTS_URL.format(voice_id="voice123")
    respx.post(url).mock(side_effect=[httpx.Response(429), httpx.ConnectError("down")])
    client = make_client(**TTS)
    assert client.post("/api/voice/speak", json={"text": "hi"}).status_code == 502
    assert client.post("/api/voice/speak", json={"text": "hi"}).status_code == 502


def test_voice_routes_need_the_access_code(make_client: MakeClient) -> None:
    client = make_client(access_code="open-sesame-2026", **STT, **TTS)
    assert client.post("/api/voice/transcribe", files=AUDIO).status_code == 401
    assert client.post("/api/voice/speak", json={"text": "hi"}).status_code == 401


@respx.mock
def test_repeated_text_is_served_from_the_cache(make_client: MakeClient) -> None:
    url = voice.ELEVENLABS_TTS_URL.format(voice_id="voice123")
    route = respx.post(url).mock(return_value=httpx.Response(200, content=b"ID3mp3"))
    client = make_client(**TTS, speak_chars_per_day=20)
    for _ in range(3):
        response = client.post("/api/voice/speak", json={"text": "SFO runs full."})
        assert response.content == b"ID3mp3"
    assert route.call_count == 1  # and only 14 of the 20 characters were spent


@respx.mock
def test_speech_stops_at_the_daily_character_budget(make_client: MakeClient) -> None:
    url = voice.ELEVENLABS_TTS_URL.format(voice_id="voice123")
    route = respx.post(url).mock(return_value=httpx.Response(200, content=b"ID3mp3"))
    client = make_client(**TTS, speak_chars_per_day=10)
    assert client.post("/api/voice/speak", json={"text": "BOS leads."}).status_code == 200
    refused = client.post("/api/voice/speak", json={"text": "PWM is third."})
    assert refused.status_code == 429
    assert "resets at midnight UTC" in refused.json()["detail"]
    assert int(refused.headers["retry-after"]) > 0
    assert route.call_count == 1


@respx.mock
def test_speech_that_never_reached_the_provider_costs_no_budget(make_client: MakeClient) -> None:
    url = voice.ELEVENLABS_TTS_URL.format(voice_id="voice123")
    respx.post(url).mock(
        side_effect=[httpx.ConnectError("down"), httpx.Response(200, content=b"ID3")]
    )
    client = make_client(**TTS, speak_chars_per_day=2)
    assert client.post("/api/voice/speak", json={"text": "hi"}).status_code == 502
    assert client.post("/api/voice/speak", json={"text": "hi"}).status_code == 200


@respx.mock
def test_speech_the_provider_may_have_billed_keeps_its_cost(make_client: MakeClient) -> None:
    url = voice.ELEVENLABS_TTS_URL.format(voice_id="voice123")
    route = respx.post(url).mock(side_effect=[httpx.ReadTimeout("slow"), httpx.Response(500)])
    client = make_client(**TTS, speak_chars_per_day=2)
    assert client.post("/api/voice/speak", json={"text": "hi"}).status_code == 502
    assert client.post("/api/voice/speak", json={"text": "hi"}).status_code == 429
    assert route.call_count == 1


@respx.mock
def test_transcriptions_stop_at_the_daily_count(make_client: MakeClient) -> None:
    route = respx.post(voice.OPENAI_TRANSCRIBE_URL).mock(
        return_value=httpx.Response(200, json={"text": "BOS?"})
    )
    client = make_client(**STT, transcriptions_per_day=1)
    assert client.post("/api/voice/transcribe", files=AUDIO).status_code == 200
    assert client.post("/api/voice/transcribe", files=AUDIO).status_code == 429
    assert route.call_count == 1


@respx.mock
def test_voice_has_its_own_per_minute_limit(make_client: MakeClient) -> None:
    url = voice.ELEVENLABS_TTS_URL.format(voice_id="voice123")
    respx.post(url).mock(return_value=httpx.Response(200, content=b"ID3mp3"))
    client = make_client(**TTS, voice_per_minute=2)
    codes = [client.post("/api/voice/speak", json={"text": f"t{i}"}).status_code for i in range(3)]
    assert codes == [200, 200, 429]
    assert client.get("/api/snapshot").status_code != 429  # chat and data keep their own limit


def test_daily_budget_resets_at_midnight_utc() -> None:
    now = [datetime(2026, 12, 6, 23, 59, 30, tzinfo=UTC)]
    budget = voice.DailyBudget(5, clock=lambda: now[0])
    assert budget.spend(5)
    assert not budget.spend(1)
    assert budget.seconds_to_reset() == 30
    now[0] += timedelta(minutes=1)
    assert budget.spend(5)


def test_a_zero_budget_means_unlimited() -> None:
    assert voice.DailyBudget(0).spend(10**9)


def test_speech_cache_keeps_the_most_recent_entries() -> None:
    cache = voice.SpeechCache(max_entries=2)
    cache.put("a", b"1")
    cache.put("b", b"2")
    assert cache.get("a") == b"1"  # "a" is now the most recent
    cache.put("c", b"3")
    assert cache.get("b") is None
    assert cache.get("a") == b"1"
    assert cache.get("c") == b"3"


def test_voice_limits_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VOICE_RATE_LIMIT_PER_MINUTE", "3")
    monkeypatch.setenv("VOICE_DAILY_CHARS", "5000")
    monkeypatch.setenv("VOICE_DAILY_TRANSCRIPTIONS", "50")
    settings = Settings.from_env()
    assert (settings.voice_per_minute, settings.speak_chars_per_day) == (3, 5000)
    assert settings.transcriptions_per_day == 50
