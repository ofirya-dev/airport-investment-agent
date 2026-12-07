import type { AgentEvent, Health, SnapshotManifest, StoredThread } from "./types";

const CODE_KEY = "airport-agent.access-code";

export class ApiError extends Error {
  readonly status: number;
  /** Seconds from the Retry-After header of a 429, else 0. */
  readonly retryAfter: number;
  constructor(status: number, message: string, retryAfter = 0) {
    super(message);
    this.status = status;
    this.retryAfter = retryAfter;
  }
}

/**
 * A message a user can act on, for any failed request: the server's own words for HTTP errors
 * (with the wait for a short rate limit), and a plain sentence for a network failure instead of
 * the browser's "Failed to fetch".
 */
export function friendlyError(error: unknown, fallback = "Something went wrong; please try again."): string {
  if (error instanceof ApiError) {
    if (error.status === 429 && error.retryAfter > 0 && error.retryAfter <= 120)
      return `Too many requests. Try again in ${error.retryAfter} seconds.`;
    return error.message || fallback;
  }
  if (error instanceof TypeError) return "Could not reach the server. Check your connection and try again.";
  return error instanceof Error && error.message ? error.message : fallback;
}

export const accessCode = {
  get: (): string | null => sessionStorage.getItem(CODE_KEY),
  set: (code: string): void => sessionStorage.setItem(CODE_KEY, code),
  clear: (): void => sessionStorage.removeItem(CODE_KEY),
};

async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  const code = accessCode.get();
  if (code) headers.set("X-Access-Code", code);
  const response = await fetch(path, { ...init, headers });
  if (!response.ok) {
    let detail = response.statusText || `HTTP ${response.status}`;
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      /* not JSON: keep the status text */
    }
    throw new ApiError(response.status, detail, Number(response.headers.get("Retry-After")) || 0);
  }
  return response;
}

function postJson(path: string, body: unknown, signal?: AbortSignal): Promise<Response> {
  return apiFetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
}

export async function getHealth(): Promise<Health> {
  return (await (await apiFetch("/api/health")).json()) as Health;
}

export async function getSnapshot(): Promise<SnapshotManifest> {
  return (await (await apiFetch("/api/snapshot")).json()) as SnapshotManifest;
}

/** A stored conversation, or null if the server does not know it (deleted or expired). */
export async function getThread(threadId: string): Promise<StoredThread | null> {
  try {
    return (await (await apiFetch(`/api/threads/${encodeURIComponent(threadId)}`)).json()) as StoredThread;
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
}

/** Removes a conversation from the user's list (the server keeps it until its retention ends). */
export async function deleteThread(threadId: string): Promise<void> {
  await apiFetch(`/api/threads/${encodeURIComponent(threadId)}`, { method: "DELETE" });
}

/**
 * Sends one message and calls `onEvent` for every SSE event until the turn ends.
 * Pass `sessionId: null` to start a conversation; resolves with the id the server issued.
 */
export async function streamChat(options: {
  sessionId: string | null;
  message: string;
  onEvent: (event: AgentEvent) => void;
  /** Called with the conversation's id as soon as the server answers, before the stream. */
  onSession?: (sessionId: string) => void;
  signal?: AbortSignal;
}): Promise<string | null> {
  const body: Record<string, string> = { message: options.message };
  if (options.sessionId) body.session_id = options.sessionId;
  const response = await postJson("/api/chat", body, options.signal);
  const sessionId = response.headers.get("X-Session-Id");
  if (sessionId) options.onSession?.(sessionId);
  if (!response.body) throw new ApiError(0, "The server sent no stream.");

  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    let boundary = buffer.indexOf("\n\n");
    while (boundary !== -1) {
      const block = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      for (const line of block.split("\n")) {
        if (line.startsWith("data: ")) options.onEvent(JSON.parse(line.slice(6)) as AgentEvent);
      }
      boundary = buffer.indexOf("\n\n");
    }
  }
  return sessionId;
}

export async function transcribe(audio: Blob): Promise<string> {
  const form = new FormData();
  const ext = audio.type.includes("mp4") ? "mp4" : audio.type.includes("ogg") ? "ogg" : "webm";
  form.append("audio", audio, `speech.${ext}`);
  const response = await apiFetch("/api/voice/transcribe", { method: "POST", body: form });
  return ((await response.json()) as { text: string }).text;
}

/** MP3 of `text` in the server's voice, or null when the server has no voice set up (501). */
export async function speak(text: string, signal?: AbortSignal): Promise<Blob | null> {
  try {
    return await (await postJson("/api/voice/speak", { text }, signal)).blob();
  } catch (error) {
    if (error instanceof ApiError && error.status === 501) return null;
    throw error;
  }
}
