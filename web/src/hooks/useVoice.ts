import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, speak, transcribe } from "@/lib/api";
import { speechChunks } from "@/lib/speech";

/** Long enough for a spoken question; short enough that a forgotten mic cannot run up a bill. */
export const MAX_RECORDING_S = 30;
const AUTO_KEY = "airport-agent.speaker";
const RATE_KEY = "airport-agent.speech-rate";
/** A 429 that lasts longer than this is the daily budget, not a burst: stay on the browser voice. */
const BUDGET_RETRY_S = 120;
/** Recent pieces of audio, so replaying an answer costs nothing and does not count against limits. */
const AUDIO_CACHE_SIZE = 24;
/** Fetch the next piece when this many seconds of the current one are left, so it plays on cleanly. */
const PREFETCH_SECONDS = 6;

export const SPEECH_RATES = [1, 1.5] as const;
export type SpeechRate = (typeof SPEECH_RATES)[number];

function pickMimeType(): string | undefined {
  const options = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg;codecs=opus"];
  return options.find((t) => MediaRecorder.isTypeSupported(t));
}

export type MicState = "idle" | "recording" | "transcribing";

/**
 * Mic: MediaRecorder -> /api/voice/transcribe -> onText, which puts the text in the composer to
 * check and send (it is never sent on its own). While recording, `analyser` taps the signal for
 * the level meter.
 */
export function useMicrophone(onText: (text: string) => void, onError: (message: string) => void) {
  const [state, setState] = useState<MicState>("idle");
  const [seconds, setSeconds] = useState(0);
  // Taps the microphone while recording, for the level meter; null otherwise.
  const [analyser, setAnalyser] = useState<AnalyserNode | null>(null);
  const audioContext = useRef<AudioContext | null>(null);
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
      void audioContext.current?.close();
      audioContext.current = null;
      setAnalyser(null);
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
    try {
      const context = new AudioContext();
      const tap = context.createAnalyser();
      tap.fftSize = 1024;
      context.createMediaStreamSource(stream).connect(tap); // measured only, never played back
      audioContext.current = context;
      setAnalyser(tap);
    } catch {
      // No Web Audio: recording still works, just without the level meter.
    }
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

  return { state, seconds, supported, toggle, analyser };
}

export type ReaderStatus = "idle" | "loading" | "playing" | "paused";

export interface ReaderState {
  messageId: string | null;
  status: ReaderStatus;
  /** The piece being read, of `chunks` pieces in all. */
  chunk: number;
  chunks: number;
}

const IDLE: ReaderState = { messageId: null, status: "idle", chunk: 0, chunks: 0 };

/**
 * Reads whole answers aloud, one at a time, in pieces: the first piece is short so speech starts
 * fast, and each next piece is fetched only when the current one is a few seconds from its end,
 * then played straight after it. A listener who stops early pays only for what they heard.
 * Play, pause, resume, restart, stop and 1x or 1.5x speed. Uses the server voice (ElevenLabs)
 * while it is set up and within its limits, else the browser's own voice, and says why once when
 * it switches. Auto-read of new answers is off until the user turns it on.
 */
export function useReader(serverVoice: boolean, onNotice: (message: string) => void) {
  const [auto, setAuto] = useState(() => localStorage.getItem(AUTO_KEY) === "on");
  const [rate, setRateState] = useState<SpeechRate>(() =>
    localStorage.getItem(RATE_KEY) === "1.5" ? 1.5 : 1,
  );
  const [state, setState] = useState<ReaderState>(IDLE);
  /** Bumped by every play and stop; async work from an older run checks it and gives up. */
  const run = useRef(0);
  const chunks = useRef<string[]>([]);
  const audio = useRef<HTMLAudioElement | null>(null);
  const next = useRef<{ index: number; player: Promise<HTMLAudioElement | null> } | null>(null);
  const abort = useRef<AbortController | null>(null);
  const cache = useRef(new Map<string, string>()); // piece of text -> object URL of its MP3
  const browserAt = useRef<number | null>(null); // the browser voice's current piece, when it is on
  const serverOn = useRef(serverVoice);
  serverOn.current = serverVoice;
  /** Set when the server voice is not set up (501) or its daily budget is spent. */
  const browserOnly = useRef(false);
  const rateRef = useRef(rate);
  rateRef.current = rate;
  const onNoticeRef = useRef(onNotice);
  onNoticeRef.current = onNotice;

  const halt = useCallback(() => {
    run.current += 1;
    abort.current?.abort();
    abort.current = null;
    next.current = null;
    if (audio.current) {
      audio.current.onended = audio.current.ontimeupdate = null;
      audio.current.pause();
    }
    audio.current = null;
    browserAt.current = null;
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
  }, []);

  const stop = useCallback(() => {
    halt();
    setState(IDLE);
  }, [halt]);

  /** Browser voice from piece `start` to the end: one utterance per piece, queued. */
  const browserFrom = useCallback((messageId: string, start: number) => {
    if (!("speechSynthesis" in window)) {
      setState(IDLE);
      return;
    }
    window.speechSynthesis.cancel();
    window.speechSynthesis.resume(); // Chrome keeps a paused state across cancel()
    const pieces = chunks.current;
    pieces.slice(start).forEach((text, offset) => {
      const utterance = new SpeechSynthesisUtterance(text);
      utterance.lang = "en-US";
      utterance.rate = rateRef.current;
      const index = start + offset;
      utterance.onstart = () => {
        browserAt.current = index;
        setState((s) => (s.messageId === messageId ? { ...s, status: "playing", chunk: index } : s));
      };
      if (index === pieces.length - 1)
        utterance.onend = () => setState((s) => (s.messageId === messageId ? IDLE : s));
      window.speechSynthesis.speak(utterance);
    });
  }, []);

  /** An Audio element for piece `index`, from the cache or the server; null means "use the
   * browser voice" (not set up, over the limit, or the request failed). */
  const load = useCallback(async (index: number, ticket: number): Promise<HTMLAudioElement | null> => {
    const text = chunks.current[index];
    if (text === undefined) return null;
    let url = cache.current.get(text);
    if (!url) {
      const controller = new AbortController();
      abort.current = controller;
      try {
        const mp3 = await speak(text, controller.signal);
        if (!mp3) {
          browserOnly.current = true; // 501: not set up on this server
          return null;
        }
        url = URL.createObjectURL(mp3);
        cache.current.set(text, url);
        if (cache.current.size > AUDIO_CACHE_SIZE) {
          const [oldest, oldUrl] = cache.current.entries().next().value as [string, string];
          URL.revokeObjectURL(oldUrl);
          cache.current.delete(oldest);
        }
      } catch (error) {
        if (controller.signal.aborted || ticket !== run.current) return null;
        if (error instanceof ApiError && error.status === 429) {
          if (error.retryAfter > BUDGET_RETRY_S) browserOnly.current = true;
          onNoticeRef.current(`${error.message} Using the browser's voice for now.`);
        }
        return null;
      }
    }
    const player = new Audio(url);
    player.preload = "auto"; // decode ahead, so the hand-over between pieces has no gap
    player.playbackRate = rateRef.current;
    return player;
  }, []);

  /** Play piece `index` (already loaded into `player`) and chain the rest. */
  const playPiece = useCallback(
    async (messageId: string, index: number, player: HTMLAudioElement, ticket: number) => {
      audio.current = player;
      player.playbackRate = rateRef.current;
      player.ontimeupdate = () => {
        const left = (player.duration - player.currentTime) / player.playbackRate;
        if (!next.current && index + 1 < chunks.current.length && left < PREFETCH_SECONDS)
          next.current = { index: index + 1, player: load(index + 1, ticket) };
      };
      player.onended = () => {
        if (ticket !== run.current) return;
        if (index + 1 >= chunks.current.length) {
          setState((s) => (s.messageId === messageId ? IDLE : s));
          return;
        }
        // A piece too short to trigger the prefetch is fetched now.
        const upcoming = next.current?.index === index + 1 ? next.current.player : load(index + 1, ticket);
        next.current = null;
        // Show "loading" only if the next piece is not ready almost at once, to avoid a flicker.
        const slow = window.setTimeout(
          () => setState((s) => (s.messageId === messageId ? { ...s, status: "loading", chunk: index + 1 } : s)),
          250,
        );
        void upcoming.then((nextPlayer) => {
          window.clearTimeout(slow);
          if (ticket !== run.current) return;
          if (nextPlayer) void playPiece(messageId, index + 1, nextPlayer, ticket);
          else browserFrom(messageId, index + 1);
        });
      };
      try {
        await player.play();
      } catch {
        if (ticket === run.current) browserFrom(messageId, index);
        return;
      }
      if (ticket === run.current)
        setState((s) => (s.messageId === messageId ? { ...s, status: "playing", chunk: index } : s));
    },
    [browserFrom, load],
  );

  /** Read an answer from the start. */
  const play = useCallback(
    async (messageId: string, markdown: string) => {
      halt();
      const ticket = run.current;
      chunks.current = speechChunks(markdown);
      if (!chunks.current.length) {
        setState(IDLE);
        return;
      }
      setState({ messageId, status: "loading", chunk: 0, chunks: chunks.current.length });
      if (!serverOn.current || browserOnly.current) {
        browserFrom(messageId, 0);
        return;
      }
      const player = await load(0, ticket);
      if (ticket !== run.current) return;
      if (player) await playPiece(messageId, 0, player, ticket);
      else browserFrom(messageId, 0);
    },
    [browserFrom, halt, load, playPiece],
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

  /** Back to the first piece; pieces already heard come from the cache. */
  const restart = useCallback(() => {
    const { messageId } = state;
    if (!messageId || !chunks.current.length) return;
    const pieces = chunks.current;
    halt();
    chunks.current = pieces;
    const ticket = run.current;
    setState({ messageId, status: "loading", chunk: 0, chunks: pieces.length });
    if (!serverOn.current || browserOnly.current) {
      browserFrom(messageId, 0);
      return;
    }
    void load(0, ticket).then((player) => {
      if (ticket !== run.current) return;
      if (player) void playPiece(messageId, 0, player, ticket);
      else browserFrom(messageId, 0);
    });
  }, [browserFrom, halt, load, playPiece, state]);

  const setRate = useCallback(
    (value: SpeechRate) => {
      localStorage.setItem(RATE_KEY, String(value));
      setRateState(value);
      rateRef.current = value;
      if (audio.current) audio.current.playbackRate = value;
      // The browser voice fixes the rate per utterance: carry on from the current piece.
      else if (browserAt.current !== null && state.messageId && state.status === "playing")
        browserFrom(state.messageId, browserAt.current);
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
