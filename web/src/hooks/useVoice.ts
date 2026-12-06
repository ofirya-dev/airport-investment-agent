import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, speak, transcribe } from "@/lib/api";
import { sentenceAt, spokenSentences } from "@/lib/speech";

/** Long enough for a spoken question; short enough that a forgotten mic cannot run up a bill. */
export const MAX_RECORDING_S = 30;
const AUTO_KEY = "airport-agent.speaker";
const RATE_KEY = "airport-agent.speech-rate";
/** A 429 that lasts longer than this is the daily budget, not a burst: stay on the browser voice. */
const BUDGET_RETRY_S = 120;
/** Recent answers' audio, so replaying one costs nothing and does not count against the limits. */
const AUDIO_CACHE_SIZE = 8;

export const SPEECH_RATES = [1, 1.5] as const;
export type SpeechRate = (typeof SPEECH_RATES)[number];

function pickMimeType(): string | undefined {
  const options = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg;codecs=opus"];
  return options.find((t) => MediaRecorder.isTypeSupported(t));
}

export type MicState = "idle" | "recording" | "transcribing";

/** Mic: MediaRecorder -> /api/voice/transcribe -> onText. */
export function useMicrophone(onText: (text: string) => void, onError: (message: string) => void) {
  const [state, setState] = useState<MicState>("idle");
  const [seconds, setSeconds] = useState(0);
  const recorder = useRef<MediaRecorder | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const ticker = useRef<number | undefined>(undefined);
  const supported = typeof window !== "undefined" && "MediaRecorder" in window && !!navigator.mediaDevices;

  const stop = useCallback(() => {
    window.clearTimeout(timer.current);
    window.clearInterval(ticker.current);
    if (recorder.current?.state === "recording") recorder.current.stop();
  }, []);

  const start = useCallback(async () => {
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch {
      onError("Microphone access was blocked. Allow it in the browser to ask by voice.");
      return;
    }
    const mimeType = pickMimeType();
    const rec = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
    const chunks: Blob[] = [];
    rec.ondataavailable = (e) => {
      if (e.data.size > 0) chunks.push(e.data);
    };
    rec.onstop = () => {
      for (const track of stream.getTracks()) track.stop();
      recorder.current = null;
      const audio = new Blob(chunks, { type: rec.mimeType || mimeType || "audio/webm" });
      if (audio.size === 0) {
        setState("idle");
        return;
      }
      setState("transcribing");
      transcribe(audio)
        .then((text) => (text ? onText(text) : onError("No speech was recognised; please try again.")))
        .catch((error: unknown) => onError(error instanceof Error ? error.message : "Transcription failed."))
        .finally(() => setState("idle"));
    };
    recorder.current = rec;
    rec.start();
    setState("recording");
    setSeconds(0);
    const startedAt = Date.now();
    ticker.current = window.setInterval(() => setSeconds(Math.floor((Date.now() - startedAt) / 1000)), 250);
    timer.current = window.setTimeout(stop, MAX_RECORDING_S * 1000);
  }, [onError, onText, stop]);

  useEffect(() => stop, [stop]);

  const toggle = useCallback(() => {
    if (state === "recording") stop();
    else if (state === "idle") void start();
  }, [start, state, stop]);

  return { state, seconds, supported, toggle };
}

export type ReaderStatus = "idle" | "loading" | "playing" | "paused";

export interface ReaderState {
  messageId: string | null;
  status: ReaderStatus;
  /** The sentences being read and the index of the one being heard now (-1 before it starts). */
  sentences: string[];
  sentence: number;
}

const IDLE: ReaderState = { messageId: null, status: "idle", sentences: [], sentence: -1 };

/**
 * Reads answers aloud, one at a time: play, pause, resume, restart, stop and 1x or 1.5x speed,
 * and which sentence is being heard, so the UI can highlight it. Uses the server voice
 * (ElevenLabs) while it is set up and within its limits, else the browser's own voice, and says
 * why once when it switches. Auto-read of new answers is off until the user turns it on.
 */
export function useReader(serverVoice: boolean, onNotice: (message: string) => void) {
  const [auto, setAuto] = useState(() => localStorage.getItem(AUTO_KEY) === "on");
  const [rate, setRateState] = useState<SpeechRate>(() =>
    localStorage.getItem(RATE_KEY) === "1.5" ? 1.5 : 1,
  );
  const [state, setState] = useState<ReaderState>(IDLE);
  const audio = useRef<HTMLAudioElement | null>(null);
  const abort = useRef<AbortController | null>(null);
  const cache = useRef(new Map<string, string>()); // spoken text -> object URL of its MP3
  const browserQueue = useRef<{ sentences: string[]; next: number } | null>(null);
  const serverOn = useRef(serverVoice);
  serverOn.current = serverVoice;
  /** Set when the server voice is not set up (501) or its daily budget is spent. */
  const browserOnly = useRef(false);
  const rateRef = useRef(rate);
  rateRef.current = rate;
  const onNoticeRef = useRef(onNotice);
  onNoticeRef.current = onNotice;

  const halt = useCallback(() => {
    abort.current?.abort();
    abort.current = null;
    if (audio.current) {
      audio.current.onended = audio.current.ontimeupdate = null;
      audio.current.pause();
    }
    audio.current = null;
    browserQueue.current = null;
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
  }, []);

  const stop = useCallback(() => {
    halt();
    setState(IDLE);
  }, [halt]);

  /** Browser voice: one utterance per sentence, so the highlight follows exactly. */
  const browserFrom = useCallback((messageId: string, sentences: string[], start: number) => {
    if (!("speechSynthesis" in window)) {
      setState(IDLE);
      return;
    }
    window.speechSynthesis.cancel();
    window.speechSynthesis.resume(); // Chrome keeps a paused state across cancel()
    browserQueue.current = { sentences, next: start };
    sentences.slice(start).forEach((text, offset) => {
      const utterance = new SpeechSynthesisUtterance(text);
      utterance.lang = "en-US";
      utterance.rate = rateRef.current;
      const index = start + offset;
      utterance.onstart = () => {
        if (browserQueue.current) browserQueue.current.next = index;
        setState((s) => (s.messageId === messageId ? { ...s, status: "playing", sentence: index } : s));
      };
      if (index === sentences.length - 1)
        utterance.onend = () => setState((s) => (s.messageId === messageId ? IDLE : s));
      window.speechSynthesis.speak(utterance);
    });
  }, []);

  const playMp3 = useCallback(async (messageId: string, sentences: string[], url: string) => {
    const player = new Audio(url);
    player.playbackRate = rateRef.current;
    player.ontimeupdate = () => {
      if (!player.duration) return;
      const index = sentenceAt(sentences, player.currentTime / player.duration);
      setState((s) => (s.messageId === messageId && s.sentence !== index ? { ...s, sentence: index } : s));
    };
    player.onended = () => setState((s) => (s.messageId === messageId ? IDLE : s));
    audio.current = player;
    await player.play();
    setState((s) => (s.messageId === messageId ? { ...s, status: "playing", sentence: 0 } : s));
  }, []);

  /** Read an answer from the start. */
  const play = useCallback(
    async (messageId: string, markdown: string) => {
      const sentences = spokenSentences(markdown);
      halt();
      if (!sentences.length) {
        setState(IDLE);
        return;
      }
      setState({ messageId, status: "loading", sentences, sentence: -1 });
      if (!serverOn.current || browserOnly.current) {
        browserFrom(messageId, sentences, 0);
        return;
      }
      const text = sentences.join(" ");
      const cached = cache.current.get(text);
      if (cached) {
        await playMp3(messageId, sentences, cached).catch(() => browserFrom(messageId, sentences, 0));
        return;
      }
      const controller = new AbortController();
      abort.current = controller;
      try {
        const mp3 = await speak(text, controller.signal);
        if (controller.signal.aborted) return;
        if (!mp3) {
          browserOnly.current = true; // 501: not set up on this server, so stay on the browser voice
          browserFrom(messageId, sentences, 0);
          return;
        }
        const url = URL.createObjectURL(mp3);
        cache.current.set(text, url);
        if (cache.current.size > AUDIO_CACHE_SIZE) {
          const [oldest, oldUrl] = cache.current.entries().next().value as [string, string];
          URL.revokeObjectURL(oldUrl);
          cache.current.delete(oldest);
        }
        await playMp3(messageId, sentences, url);
      } catch (error) {
        if (controller.signal.aborted) return;
        if (error instanceof ApiError && error.status === 429) {
          if (error.retryAfter > BUDGET_RETRY_S) browserOnly.current = true;
          onNoticeRef.current(`${error.message} Using the browser's voice for now.`);
        }
        browserFrom(messageId, sentences, 0);
      }
    },
    [browserFrom, halt, playMp3],
  );

  const pause = useCallback(() => {
    if (audio.current) audio.current.pause();
    else if ("speechSynthesis" in window) window.speechSynthesis.pause();
    setState((s) => (s.status === "playing" ? { ...s, status: "paused" } : s));
  }, []);

  const resume = useCallback(() => {
    if (audio.current) void audio.current.play();
    else if ("speechSynthesis" in window) window.speechSynthesis.resume();
    setState((s) => (s.status === "paused" ? { ...s, status: "playing" } : s));
  }, []);

  /** Play, pause or resume this answer, whichever fits. */
  const toggle = useCallback(
    (messageId: string, markdown: string) => {
      if (state.messageId === messageId && state.status === "playing") pause();
      else if (state.messageId === messageId && state.status === "paused") resume();
      else if (!(state.messageId === messageId && state.status === "loading")) void play(messageId, markdown);
    },
    [pause, play, resume, state.messageId, state.status],
  );

  const restart = useCallback(() => {
    const { messageId, sentences } = state;
    if (!messageId || !sentences.length) return;
    if (audio.current) {
      audio.current.currentTime = 0;
      void audio.current.play();
      setState((s) => ({ ...s, status: "playing", sentence: 0 }));
    } else {
      browserFrom(messageId, sentences, 0);
    }
  }, [browserFrom, state]);

  const setRate = useCallback(
    (next: SpeechRate) => {
      localStorage.setItem(RATE_KEY, String(next));
      setRateState(next);
      rateRef.current = next;
      if (audio.current) audio.current.playbackRate = next;
      // The browser voice fixes the rate per utterance: carry on from the current sentence.
      else if (browserQueue.current && state.messageId && state.status === "playing")
        browserFrom(state.messageId, browserQueue.current.sentences, browserQueue.current.next);
    },
    [browserFrom, state.messageId, state.status],
  );

  const toggleAuto = useCallback(() => {
    setAuto((on) => {
      localStorage.setItem(AUTO_KEY, on ? "off" : "on");
      return !on;
    });
  }, []);

  // Escape stops reading.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") stop();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [stop]);

  useEffect(
    () => () => {
      halt();
      for (const url of cache.current.values()) URL.revokeObjectURL(url);
    },
    [halt],
  );

  return { state, auto, toggleAuto, rate, setRate, play, toggle, pause, resume, restart, stop };
}

export type Reader = ReturnType<typeof useReader>;
