import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, deleteThread, getThread, streamChat } from "@/lib/api";
import type { AgentEvent, AssistantMessage, ChatMessage, StoredThread } from "@/lib/types";

const INDEX_KEY = "airport-agent.threads";
const ACTIVE_KEY = "airport-agent.active-thread";
const MAX_LISTED = 50;

export function applyEvent(message: AssistantMessage, event: AgentEvent): AssistantMessage {
  switch (event.type) {
    case "tool_call":
      return {
        ...message,
        tools: [
          ...message.tools,
          { id: event.id, name: event.name, arguments: event.arguments, startedAt: performance.now() },
        ],
      };
    case "tool_result":
      return {
        ...message,
        tools: message.tools.map((t) =>
          t.id === event.id
            ? {
                ...t,
                ok: event.ok,
                result: event.result,
                error: event.error,
                durationMs: Math.round(performance.now() - t.startedAt),
              }
            : t,
        ),
      };
    case "reasoning":
      return { ...message, reasoning: (message.reasoning ?? "") + event.text };
    case "text_delta":
      return { ...message, text: message.text + event.text };
    case "final":
      return { ...message, text: event.text, grounding: event.grounding, trace: event.trace, status: "done" };
    case "error":
      return { ...message, status: "error", error: event.message };
  }
}

const newId = (): string => crypto.randomUUID();

/** Stored turns back into messages, rendered exactly as they were live. */
function restore(thread: StoredThread): ChatMessage[] {
  return thread.turns.flatMap((turn): ChatMessage[] => {
    const empty: AssistantMessage = { id: newId(), role: "assistant", text: "", tools: [], status: "streaming" };
    let answer = turn.events.reduce(applyEvent, empty);
    answer = {
      ...answer,
      restored: true,
      tools: answer.tools.map((t) => ({ ...t, durationMs: undefined })), // live timings are not stored
    };
    if (answer.status === "streaming") answer = { ...answer, status: "error", error: "This answer was interrupted." };
    return [{ id: newId(), role: "user", text: turn.message }, answer];
  });
}

/** One conversation. `key` is local and stable; `serverId` arrives with the first answer. */
export interface Thread {
  key: string;
  serverId: string | null;
  title: string;
  updatedAt: number;
  messages: ChatMessage[];
  busy: boolean;
  /** Messages are in memory (a listed thread is fetched on first open). */
  loaded: boolean;
  /** A listed thread that could not be opened: the server no longer has it, or the request failed. */
  unavailable?: "gone" | "error";
}

interface IndexEntry {
  id: string;
  title: string;
  updatedAt: number;
}

function readIndex(): IndexEntry[] {
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem(INDEX_KEY) ?? "[]");
    return Array.isArray(parsed) ? (parsed as IndexEntry[]).filter((e) => typeof e?.id === "string") : [];
  } catch {
    return [];
  }
}

const draft = (): Thread => ({
  key: newId(),
  serverId: null,
  title: "New conversation",
  updatedAt: Date.now(),
  messages: [],
  busy: false,
  loaded: true,
});

/**
 * The user's conversations: a list kept in this browser (ids and titles only; the server holds
 * the content), one open at a time, any number answering at once. Switching threads never stops
 * an answer in progress.
 */
export function useThreads(onAnswer?: (text: string, messageId: string, threadKey: string) => void) {
  const [threads, setThreads] = useState<Thread[]>(() => {
    const listed = readIndex().map(
      (e): Thread => ({ key: e.id, serverId: e.id, title: e.title, updatedAt: e.updatedAt, messages: [], busy: false, loaded: false }),
    );
    return [draft(), ...listed];
  });
  const [activeKey, setActiveKey] = useState<string>(() => {
    const saved = localStorage.getItem(ACTIVE_KEY);
    return saved && readIndex().some((e) => e.id === saved) ? saved : "";
  });
  const [needsAccessCode, setNeedsAccessCode] = useState(false);
  const [reload, setReload] = useState(0); // bumped to retry a fetch that needed the access code
  const controllers = useRef(new Map<string, AbortController>());
  const pending = useRef<{ key: string; text: string } | null>(null);
  const threadsRef = useRef(threads);
  threadsRef.current = threads;

  const update = useCallback((key: string, change: (t: Thread) => Thread) => {
    setThreads((all) => all.map((t) => (t.key === key ? change(t) : t)));
  }, []);

  // The open thread; an empty key means the draft at the top of the list.
  const active = threads.find((t) => t.key === activeKey) ?? threads.find((t) => !t.serverId) ?? threads[0]!;

  // Persist the list (threads the server knows) and which one is open.
  useEffect(() => {
    const index: IndexEntry[] = threads
      .filter((t) => t.serverId)
      .sort((a, b) => b.updatedAt - a.updatedAt)
      .slice(0, MAX_LISTED)
      .map((t) => ({ id: t.serverId!, title: t.title, updatedAt: t.updatedAt }));
    localStorage.setItem(INDEX_KEY, JSON.stringify(index));
    if (active.serverId) localStorage.setItem(ACTIVE_KEY, active.serverId);
    else localStorage.removeItem(ACTIVE_KEY);
  }, [threads, active.serverId]);

  // Fetch a listed thread's content the first time it is opened. A thread the server no longer
  // has (expired, or kept by an older demo that lost it on an update) stays listed and says so,
  // rather than vanishing on click; asking in it again starts it afresh on the server.
  useEffect(() => {
    if (active.loaded || !active.serverId || active.unavailable) return;
    const { key, serverId } = active;
    let cancelled = false;
    getThread(serverId)
      .then((stored) => {
        if (cancelled) return;
        if (stored) update(key, (t) => ({ ...t, title: stored.title, messages: restore(stored), loaded: true }));
        else update(key, (t) => ({ ...t, loaded: true, unavailable: "gone" }));
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        if (error instanceof ApiError && error.status === 401) setNeedsAccessCode(true);
        else update(key, (t) => ({ ...t, unavailable: "error" }));
      });
    return () => {
      cancelled = true;
    };
  }, [active, reload, update]);

  const send = useCallback(
    async (raw: string, key: string | undefined = undefined) => {
      key ??= active.key;
      const text = raw.trim();
      const thread = threadsRef.current.find((t) => t.key === key);
      if (!text || !thread || thread.busy) return;
      const userId = newId();
      const assistantId = newId();
      const isNew = !thread.serverId;
      update(key, (t) => ({
        ...t,
        title: isNew ? text : t.title,
        updatedAt: Date.now(),
        busy: true,
        loaded: true,
        unavailable: undefined,
        messages: [
          ...t.messages,
          { id: userId, role: "user", text },
          { id: assistantId, role: "assistant", text: "", tools: [], status: "streaming" },
        ],
      }));
      if (isNew) {
        setActiveKey(key); // keep this thread open while a fresh draft takes the top of the list
        setThreads((all) => (all.some((t) => !t.serverId && t.key !== key && !t.messages.length) ? all : [draft(), ...all]));
      }
      const abort = new AbortController();
      controllers.current.set(key, abort);
      const updateAnswer = (change: (m: AssistantMessage) => AssistantMessage) =>
        update(key, (t) => ({
          ...t,
          messages: t.messages.map((m) => (m.id === assistantId && m.role === "assistant" ? change(m) : m)),
        }));

      let answer: string | null = null;
      const run = (serverId: string | null) =>
        streamChat({
          sessionId: serverId,
          message: text,
          signal: abort.signal,
          onSession: (id) => update(key, (t) => ({ ...t, serverId: id })),
          onEvent: (event) => {
            if (event.type === "final") answer = event.text;
            updateAnswer((m) => applyEvent(m, event));
          },
        });

      try {
        try {
          await run(thread.serverId);
        } catch (error) {
          // The server no longer knows this thread (deleted elsewhere or expired): start it anew.
          if (!(error instanceof ApiError && error.status === 404 && thread.serverId)) throw error;
          update(key, (t) => ({ ...t, serverId: null }));
          await run(null);
        }
        updateAnswer((m) => (m.status === "streaming" ? { ...m, status: "error", error: "The answer was cut off." } : m));
        if (answer) onAnswer?.(answer, assistantId, key);
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) {
          pending.current = { key, text };
          update(key, (t) => ({ ...t, messages: t.messages.filter((m) => m.id !== userId && m.id !== assistantId) }));
          setNeedsAccessCode(true);
        } else if (abort.signal.aborted) {
          updateAnswer((m) => ({ ...m, status: "done", text: m.text || "_Stopped._" }));
        } else {
          const message = error instanceof Error ? error.message : "Something went wrong.";
          updateAnswer((m) => ({ ...m, status: "error", error: message }));
        }
      } finally {
        controllers.current.delete(key);
        update(key, (t) => ({ ...t, busy: false, updatedAt: Date.now() }));
      }
    },
    [active.key, onAnswer, update],
  );

  const stop = useCallback((key: string = active.key) => controllers.current.get(key)?.abort(), [active.key]);

  /** Open the empty draft (there is always one) to ask a new question; returns its key. */
  const startNew = useCallback((): string => {
    const existing = threadsRef.current.find((t) => !t.serverId && t.messages.length === 0);
    if (existing) {
      setActiveKey(existing.key);
      return existing.key;
    }
    const fresh = draft();
    threadsRef.current = [fresh, ...threadsRef.current]; // visible to a send in the same tick
    setThreads((all) => [fresh, ...all]);
    setActiveKey(fresh.key);
    return fresh.key;
  }, []);

  /** Remove a thread from the list. The server hides it and keeps it until retention ends. */
  const remove = useCallback(
    (key: string) => {
      const thread = threadsRef.current.find((t) => t.key === key);
      if (!thread) return;
      controllers.current.get(key)?.abort();
      if (thread.serverId) void deleteThread(thread.serverId).catch(() => undefined);
      setThreads((all) => {
        const rest = all.filter((t) => t.key !== key);
        return rest.some((t) => !t.serverId) ? rest : [draft(), ...rest];
      });
      if (key === active.key) setActiveKey("");
    },
    [active.key],
  );

  /** Try again to open a thread whose fetch failed. */
  const retryLoad = useCallback((key: string) => update(key, (t) => ({ ...t, unavailable: undefined })), [update]);

  const retryWithCode = useCallback(() => {
    setNeedsAccessCode(false);
    setReload((n) => n + 1); // refetch a thread that hit 401
    const next = pending.current;
    pending.current = null;
    if (next) void send(next.text, next.key);
  }, [send]);

  const listed = threads.filter((t) => t.serverId || t.messages.length).sort((a, b) => b.updatedAt - a.updatedAt);

  return {
    threads: listed,
    active,
    select: setActiveKey,
    startNew,
    send,
    stop,
    remove,
    retryLoad,
    needsAccessCode,
    retryWithCode,
  };
}

export type Threads = ReturnType<typeof useThreads>;
