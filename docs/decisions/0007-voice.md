# 0007. Voice: OpenAI speech-to-text, ElevenLabs text-to-speech, browser fallback

Date: 2026-12-06. Status: accepted.

## Context

Voice is a bonus in the brief. Answers contain airport codes and numbers, so transcription must
handle "SFO" and "LAX", and the spoken voice should be clear. Keys must stay on the server. The
app must still work, with voice, when no text-to-speech key is configured.

## Options

| Option | Build time here | Pros | Cons |
|---|---|---|---|
| **OpenAI STT + ElevenLabs TTS, browser voice fallback** | ~3 h | Good transcription of codes and numbers; natural voice; works without the TTS key | Two vendors; audio leaves the browser |
| Browser only (Web Speech API) | ~1 h | No keys, no cost | Recognition quality and support vary by browser (weak outside Chrome); robotic voices |
| OpenAI STT + OpenAI TTS | ~2 h | One vendor and key | Voice quality behind ElevenLabs for long answers |
| OpenAI Realtime (speech-to-speech) | ~6 h | Lowest latency, natural turn-taking | Bypasses the text pipeline, so the grounding check and trace are harder; higher cost; WebRTC work |

## Decision

`POST /api/voice/transcribe` sends recorded audio to OpenAI speech-to-text and returns text,
which then goes through the normal chat path. `POST /api/voice/speak` returns ElevenLabs audio
(`ELEVENLABS_API_KEY`, `ELEVENLABS_VOICE_ID`). When those are not set it returns 501 and the UI
uses the browser's `speechSynthesis`.

## Consequences

- Voice questions get the same tools, grounding check and trace as typed ones.
- Latency is higher than speech-to-speech: record, transcribe, answer, then speak.
- A data-processing note is needed for clients: audio goes to OpenAI, answer text to ElevenLabs.

## What would change it

A hands-free use case (for example in a car or on site) where latency matters most: then the
Realtime API, with tool calls still going through the same registry.
