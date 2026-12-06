import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, speak, transcribe } from "@/lib/api";

/** Long enough for a spoken question; short enough that a forgotten mic cannot run up a bill. */
export const MAX_RECORDING_S = 30;
/** About 40 seconds of speech: the gist of the answer. The cards and the text carry the detail. */
const MAX_SPOKEN_CHARS = 600;
const SPEAKER_KEY = "airport-agent.speaker";
/** A 429 that lasts longer than this is the daily budget, not a burst: stay on the browser voice. */
const BUDGET_RETRY_S = 120;

/**
 * Markdown to a short spoken summary: tables, code and list markers dropped, then whole sentences
 * up to MAX_SPOKEN_CHARS, so the voice reads the conclusion rather than every number.
 */
export function toSpeech(markdown: string): string {
  const plain = markdown
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/^\s*\|.*$/gm, "")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/[*_`#>|]/g, " ")
    .replace(/^\s*(?:[-+]|\d+\.)\s+/gm, "")
    .replace(/\s+/g, " ")
    .trim();
  if (plain.length <= MAX_SPOKEN_CHARS) return plain;
  // Split after . ! ? followed by a space, so decimals such as 81.7% stay whole.
  let out = "";
  for (const sentence of plain.split(/(?<=[.!?])\s+/)) {
    const next = out ? `${out} ${sentence}` : sentence;
    if (next.length > MAX_SPOKEN_CHARS) break;
    out = next;
  }
  return out || plain.slice(0, MAX_SPOKEN_CHARS);
}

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

/**
 * Speaker: reads the gist of each answer aloud, off until the user turns it on. Uses the server
 * voice (ElevenLabs) while it is set up and within its limits, else the browser's own voice, and
 * says why once when it switches.
 */
export function useSpeaker(serverVoice: boolean, onNotice: (message: string) => void) {
  const [enabled, setEnabled] = useState(() => localStorage.getItem(SPEAKER_KEY) === "on");
  const [speaking, setSpeaking] = useState(false);
  const audio = useRef<HTMLAudioElement | null>(null);
  const abort = useRef<AbortController | null>(null);
  const serverOn = useRef(serverVoice);
  serverOn.current = serverVoice;
  /** Set when the server voice is not set up (501) or its daily budget is spent: browser voice for the session. */
  const browserOnly = useRef(false);
  const onNoticeRef = useRef(onNotice);
  onNoticeRef.current = onNotice;

  const silence = useCallback(() => {
    abort.current?.abort();
    abort.current = null;
    if (audio.current) {
      audio.current.pause();
      URL.revokeObjectURL(audio.current.src);
    }
    audio.current = null;
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
    setSpeaking(false);
  }, []);

  const browserSay = useCallback((text: string) => {
    if (!("speechSynthesis" in window)) {
      setSpeaking(false);
      return;
    }
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = "en-US";
    utterance.onend = utterance.onerror = () => setSpeaking(false);
    window.speechSynthesis.speak(utterance);
  }, []);

  const say = useCallback(
    async (markdown: string) => {
      const text = toSpeech(markdown);
      if (!text) return;
      silence();
      setSpeaking(true);
      if (!serverOn.current || browserOnly.current) {
        browserSay(text);
        return;
      }
      const controller = new AbortController();
      abort.current = controller;
      try {
        const mp3 = await speak(text, controller.signal);
        if (controller.signal.aborted) return;
        if (!mp3) {
          browserOnly.current = true; // 501: not set up on this server, so stay on the browser voice
          browserSay(text);
          return;
        }
        const player = new Audio(URL.createObjectURL(mp3));
        player.onended = player.onerror = () => setSpeaking(false);
        audio.current = player;
        await player.play();
      } catch (error) {
        if (controller.signal.aborted) return;
        if (error instanceof ApiError && error.status === 429) {
          if (error.retryAfter > BUDGET_RETRY_S) browserOnly.current = true;
          onNoticeRef.current(`${error.message} Using the browser's voice for now.`);
        }
        browserSay(text);
      }
    },
    [browserSay, silence],
  );

  const toggle = useCallback(() => {
    setEnabled((on) => {
      localStorage.setItem(SPEAKER_KEY, on ? "off" : "on");
      if (on) silence();
      return !on;
    });
  }, [silence]);

  // Escape stops the current answer without turning the speaker off.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") silence();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [silence]);

  useEffect(() => silence, [silence]);

  return { enabled, speaking, toggle, stop: silence, say };
}
