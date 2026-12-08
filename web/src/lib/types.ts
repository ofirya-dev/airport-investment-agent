/** Mirrors the agent's AgentEvent union (src/airport_agent/agent), as sent over /api/chat. */

export type JsonObject = { [key: string]: unknown };

export interface ToolCallEvent {
  type: "tool_call";
  id: string;
  name: string;
  arguments: JsonObject;
}

export interface ToolResultEvent {
  type: "tool_result";
  id: string;
  name: string;
  ok: boolean;
  result: JsonObject | null;
  error: string | null;
}

export interface TextDeltaEvent {
  type: "text_delta";
  text: string;
}

/** Part of the model's reasoning summary: progress, not part of the answer. */
export interface ReasoningEvent {
  type: "reasoning";
  text: string;
}

export interface Grounding {
  ok: boolean;
  unsupported_numbers: string[];
  checked_numbers: number;
  /** Numbers found only in the user's own messages: allowed, but not verified by a tool. */
  user_supplied_numbers?: string[];
}

export interface Trace {
  turn_id: string;
  model: string;
  steps: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number | null;
  latency_ms: number;
  tool_calls: string[];
}

export interface FinalEvent {
  type: "final";
  text: string;
  grounding: Grounding;
  trace: Trace;
}

export interface ErrorEvent {
  type: "error";
  message: string;
}

export type AgentEvent = ToolCallEvent | ToolResultEvent | TextDeltaEvent | ReasoningEvent | FinalEvent | ErrorEvent;

/** A stored conversation, as GET /api/threads/{id} returns it. Turns hold every event except text deltas. */
export interface StoredThread {
  id: string;
  title: string;
  created_at: number;
  updated_at: number;
  turns: { message: string; events: AgentEvent[] }[];
}

/** One tool invocation as the UI tracks it: the call, its result and the time between them. */
export interface ToolRun {
  id: string;
  name: string;
  arguments: JsonObject;
  startedAt: number;
  durationMs?: number;
  ok?: boolean;
  result?: JsonObject | null;
  error?: string | null;
}

export interface UserMessage {
  id: string;
  role: "user";
  text: string;
}

export interface AssistantMessage {
  id: string;
  role: "assistant";
  text: string;
  tools: ToolRun[];
  status: "streaming" | "done" | "error";
  error?: string;
  grounding?: Grounding;
  trace?: Trace;
  /** The model's reasoning summary so far, shown as progress while it works. */
  reasoning?: string;
  /** True for answers restored from storage: shown at once, not revealed gradually. */
  restored?: boolean;
}

export type ChatMessage = UserMessage | AssistantMessage;

export interface SnapshotTable {
  table: string;
  /** The publisher's own name for the dataset. */
  title: string;
  url: string;
  kind: string;
  /** The periods the snapshot uses. */
  coverage: string;
  publisher?: string;
  /** YYYY-MM-DD the publisher last updated the data, when it says. */
  updated?: string | null;
  rows: number;
}

export interface SnapshotManifest {
  built_at: string;
  tables: SnapshotTable[];
}

export interface Health {
  status: string;
  version: string;
  access_code_required: boolean;
  voice: { transcribe: boolean; speak: boolean };
}
