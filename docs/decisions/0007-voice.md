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
which then goes through the normal chat path. The model is `gpt-transcribe` (USD 0.0045 per
minute), which replaces the gpt-4o transcribe models; OpenAI shuts those down on 2027-02-26. `POST /api/voice/speak` returns ElevenLabs audio
(`ELEVENLABS_API_KEY`, `ELEVENLABS_VOICE_ID`) from `eleven_v4_turbo`, ElevenLabs' current real-time
model (USD 0.04 per 1,000 characters, the same as Flash v2.5). When those are not set it returns 501 and the UI
uses the browser's `speechSynthesis`.

Both APIs bill per use, so voice is shaped to stay cheap without getting in the way:

- Each answer has listen controls: play or pause, restart, stop, and 1x or 1.5x speed. While it
  is read, the sentence being heard is tinted in the text, so the listener can follow along. The
  tint follows the audio by sentence, assuming speech time is proportional to characters; exact
  word timing would need ElevenLabs' timestamped endpoint. Replaying an answer reuses its audio.
- Auto-read of new answers is off until the user turns it on. Either way the voice reads a short
  summary of each answer (whole sentences up to about 600 characters, tables left out), only once
  the answer is complete. Sending a new question, the stop button or Escape cuts it off.
- Recording stops by itself after 30 seconds, with a visible timer.
- Voice routes have their own per-client limit (`VOICE_RATE_LIMIT_PER_MINUTE`, default 6) and a
  shared daily budget that resets at midnight UTC: 20,000 characters of speech
  (`VOICE_DAILY_CHARS`, about 30 spoken answers) and 200 transcriptions
  (`VOICE_DAILY_TRANSCRIPTIONS`). Past either, the API returns 429 and the UI says so once and
  switches to the browser's voice. A request that never reached the provider gives its budget
  back; a timeout or provider error keeps it, since it may have been billed.
- Recent speech is cached in memory, so replaying an answer costs nothing.

## Consequences

- Voice questions get the same tools, grounding check and trace as typed ones.
- Latency is higher than speech-to-speech: record, transcribe, answer, then speak.
- A data-processing note is needed for clients: audio goes to OpenAI, answer text to ElevenLabs.

## What would change it

A hands-free use case (for example in a car or on site) where latency matters most: then the
Realtime API, with tool calls still going through the same registry.
