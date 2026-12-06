import { useCallback, useEffect, useRef, useState } from "react";
import { speak, transcribe } from "@/lib/api";

const MAX_RECORDING_MS = 60_000;
const MAX_SPOKEN_CHARS = 2_500;
const SPEAKER_KEY = "airport-agent.speaker";

/** Markdown to plain sentences for the voice: no symbols, tables reduced to their text. */
export function toSpeech(markdown: string): string {
  return markdown
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/^\s*\|?\s*:?-{2,}.*$/gm, "")
    .replace(/[|*_`#>]/g, " ")
    .replace(/^\s*[-+]\s+/gm, "")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, MAX_SPOKEN_CHARS);
}

function pickMimeType(): string | undefined {
  const options = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg;codecs=opus"];
  return options.find((t) => MediaRecorder.isTypeSupported(t));
}

export type MicState = "idle" | "recording" | "transcribing";

/** Mic: MediaRecorder -> /api/voice/transcribe -> onText. */
export function useMicrophone(onText: (text: string) => void, onError: (message: string) => void) {
  const [state, setState] = useState<MicState>("idle");
  const recorder = useRef<MediaRecorder | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const supported = typeof window !== "undefined" && "MediaRecorder" in window && !!navigator.mediaDevices;

  const stop = useCallback(() => {
    window.clearTimeout(timer.current);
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
    timer.current = window.setTimeout(stop, MAX_RECORDING_MS);
  }, [onError, onText, stop]);

  useEffect(() => stop, [stop]);

  const toggle = useCallback(() => {
    if (state === "recording") stop();
    else if (state === "idle") void start();
  }, [start, state, stop]);

  return { state, supported, toggle };
}

/** Speaker: reads answers aloud with the server voice (ElevenLabs), else the browser's voice. */
export function useSpeaker(serverVoice: boolean) {
  const [enabled, setEnabled] = useState(() => localStorage.getItem(SPEAKER_KEY) === "on");
  const audio = useRef<HTMLAudioElement | null>(null);
  const abort = useRef<AbortController | null>(null);
  const useServer = useRef(serverVoice);
  useServer.current = serverVoice;

  const silence = useCallback(() => {
    abort.current?.abort();
    audio.current?.pause();
    if (audio.current) URL.revokeObjectURL(audio.current.src);
    audio.current = null;
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
  }, []);

  const browserSay = useCallback((text: string) => {
    if (!("speechSynthesis" in window)) return;
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = "en-US";
    window.speechSynthesis.speak(utterance);
  }, []);

  const say = useCallback(
    async (markdown: string) => {
      const text = toSpeech(markdown);
      if (!text) return;
      silence();
      if (!useServer.current) {
        browserSay(text);
        return;
      }
      const controller = new AbortController();
      abort.current = controller;
      try {
        const mp3 = await speak(text, controller.signal);
        if (!mp3) {
          useServer.current = false; // 501: not configured, so stay on the browser voice
          browserSay(text);
          return;
        }
        const player = new Audio(URL.createObjectURL(mp3));
        audio.current = player;
        await player.play();
      } catch {
        if (!controller.signal.aborted) browserSay(text);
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

  useEffect(() => silence, [silence]);

  return { enabled, toggle, say };
}
