import { useCallback, useRef, useState } from "react";
import { ApiError, resetSession, streamChat } from "@/lib/api";
import type { AgentEvent, AssistantMessage, ChatMessage } from "@/lib/types";

function applyEvent(message: AssistantMessage, event: AgentEvent): AssistantMessage {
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
    case "text_delta":
      return { ...message, text: message.text + event.text };
    case "final":
      return {
        ...message,
        text: event.text,
        grounding: event.grounding,
        trace: event.trace,
        status: "done",
      };
    case "error":
      return { ...message, status: "error", error: event.message };
  }
}

const newId = (): string => crypto.randomUUID();

export interface UseChat {
  messages: ChatMessage[];
  busy: boolean;
  needsAccessCode: boolean;
  send: (text: string) => Promise<void>;
  stop: () => void;
  reset: () => Promise<void>;
  /** Call after the user enters an access code; resends the message that hit 401. */
  retryWithCode: () => void;
}

export function useChat(onAnswer?: (text: string, messageId: string) => void): UseChat {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [busy, setBusy] = useState(false);
  const [needsAccessCode, setNeedsAccessCode] = useState(false);
  const sessionId = useRef<string | null>(null);
  const controller = useRef<AbortController | null>(null);
  const pending = useRef<string | null>(null);

  const updateAssistant = useCallback((id: string, update: (m: AssistantMessage) => AssistantMessage) => {
    setMessages((all) => all.map((m) => (m.id === id && m.role === "assistant" ? update(m) : m)));
  }, []);

  const send = useCallback(
    async (raw: string) => {
      const text = raw.trim();
      if (!text || controller.current) return;
      const userId = newId();
      const assistantId = newId();
      setMessages((all) => [
        ...all,
        { id: userId, role: "user", text },
        { id: assistantId, role: "assistant", text: "", tools: [], status: "streaming" },
      ]);
      setBusy(true);
      const abort = new AbortController();
      controller.current = abort;

      let answer: string | null = null;
      const run = (session: string | null) =>
        streamChat({
          sessionId: session,
          message: text,
          signal: abort.signal,
          onEvent: (event) => {
            if (event.type === "final") answer = event.text;
            updateAssistant(assistantId, (m) => applyEvent(m, event));
          },
        });

      try {
        let issued: string | null;
        try {
          issued = await run(sessionId.current);
        } catch (error) {
          // The server forgot the session (restart or expiry): start a new conversation.
          if (!(error instanceof ApiError && error.status === 404 && sessionId.current)) throw error;
          sessionId.current = null;
          issued = await run(null);
        }
        if (issued) sessionId.current = issued;
        updateAssistant(assistantId, (m) =>
          m.status === "streaming" ? { ...m, status: "error", error: "The answer was cut off." } : m,
        );
        if (answer) onAnswer?.(answer, assistantId);
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) {
          pending.current = text;
          setMessages((all) => all.filter((m) => m.id !== userId && m.id !== assistantId));
          setNeedsAccessCode(true);
        } else if (abort.signal.aborted) {
          updateAssistant(assistantId, (m) => ({ ...m, status: "done", text: m.text || "_Stopped._" }));
        } else {
          const message = error instanceof Error ? error.message : "Something went wrong.";
          updateAssistant(assistantId, (m) => ({ ...m, status: "error", error: message }));
        }
      } finally {
        controller.current = null;
        setBusy(false);
      }
    },
    [onAnswer, updateAssistant],
  );

  const stop = useCallback(() => controller.current?.abort(), []);

  const reset = useCallback(async () => {
    controller.current?.abort();
    const previous = sessionId.current;
    sessionId.current = null;
    setMessages([]);
    if (previous) await resetSession(previous).catch(() => undefined);
  }, []);

  const retryWithCode = useCallback(() => {
    setNeedsAccessCode(false);
    const text = pending.current;
    pending.current = null;
    if (text) void send(text);
  }, [send]);

  return { messages, busy, needsAccessCode, send, stop, reset, retryWithCode };
}
