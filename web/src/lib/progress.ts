import type { AssistantMessage, JsonObject } from "./types";

export const REGION_NAMES: Record<string, string> = {
  "new-england": "New England",
  "middle-atlantic": "Middle Atlantic",
  "east-north-central": "East North Central",
  "west-north-central": "West North Central",
  "south-atlantic": "South Atlantic",
  "east-south-central": "East South Central",
  "west-south-central": "West South Central",
  mountain: "Mountain",
  pacific: "Pacific",
  la: "Los Angeles area",
  sf: "San Francisco Bay Area",
  nyc: "New York area",
  dc: "Washington area",
  oc: "Orange County",
  vegas: "Las Vegas",
};

const codes = (value: unknown): string =>
  Array.isArray(value) ? value.filter((v) => typeof v === "string").join(", ") : "";
const str = (value: unknown): string => (typeof value === "string" ? value : "");
const region = (args: JsonObject): string => REGION_NAMES[str(args.region)] ?? "";

/** What a tool call is doing, in plain words, for the progress line. */
export function describeTool(name: string, args: JsonObject): string {
  switch (name) {
    case "resolve_airports":
      return "Looking up the airports";
    case "list_region_airports":
      return `Listing airports in ${region(args) || "the region"}`;
    case "airport_profile":
      return `Reading the profile of ${codes(args.airports) || "the airport"}`;
    case "rank_airports":
      return `Scoring ${region(args) || codes(args.airports) || "US"} airports for expansion`;
    case "compare_congestion":
      return `Comparing congestion at ${codes(args.airports)}`;
    case "long_haul_share":
      return `Measuring the long-haul share at ${str(args.airport)}`;
    case "unmet_demand":
      return `Estimating unmet demand at ${str(args.airport)}`;
    case "live_airport_status":
      return `Checking live FAA status for ${codes(args.airports)}`;
    default:
      return `Running ${name.replaceAll("_", " ")}`;
  }
}

/** The latest step of the model's reasoning summary: its last heading or paragraph, short. */
export function latestReasoning(reasoning: string): string {
  const parts = reasoning
    .split(/\n\s*\n/)
    .map((p) => p.replace(/\*\*/g, "").trim())
    .filter(Boolean);
  const last = parts.at(-1) ?? "";
  return last.length > 160 ? `${last.slice(0, 159).trimEnd()}…` : last;
}

export interface WorkStep {
  key: string;
  label: string;
  state: "running" | "done" | "failed";
  /** A finer line under the step: the tool's name, or the model's reasoning summary. */
  detail?: string;
}

/**
 * How an answer is being worked out, as steps a reader can follow: understanding the question,
 * each analysis that ran (in plain words), then writing the answer.
 */
export function workSteps(message: AssistantMessage): WorkStep[] {
  const live = message.status === "streaming";
  const planned = message.tools.length > 0 || message.text.length > 0 || !live;
  const steps: WorkStep[] = [
    {
      key: "plan",
      label: "Reading the question and choosing the analysis",
      state: planned ? "done" : "running",
      detail: message.reasoning ? latestReasoning(message.reasoning) : undefined,
    },
  ];
  for (const t of message.tools) {
    steps.push({
      key: t.id,
      label: describeTool(t.name, t.arguments),
      state: t.ok === undefined ? (live ? "running" : "failed") : t.ok ? "done" : "failed",
      detail: t.name,
    });
  }
  const toolsDone = message.tools.every((t) => t.ok !== undefined);
  // The model composing its reply. Printing on screen runs alongside and after it, so the step
  // says "preparing", not "writing"; "from the results" only when tools ran.
  if (message.text || !live || (message.tools.length > 0 && toolsDone))
    steps.push({
      key: "write",
      label: message.tools.length ? "Preparing the answer from the results" : "Preparing the answer",
      state: live ? "running" : message.status === "error" ? "failed" : "done",
    });
  return steps;
}
