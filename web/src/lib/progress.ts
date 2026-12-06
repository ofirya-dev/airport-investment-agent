import type { AssistantMessage, JsonObject } from "./types";

const REGION_NAMES: Record<string, string> = {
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
function latestReasoning(reasoning: string): string {
  const parts = reasoning.split(/\n\s*\n/).map((p) => p.replace(/\*\*/g, "").trim()).filter(Boolean);
  const last = parts.at(-1) ?? "";
  return last.length > 140 ? `${last.slice(0, 139).trimEnd()}…` : last;
}

/**
 * One line saying what an answer in progress is doing: the tool running now, else the model's
 * latest reasoning step, else a generic line. Null once text is streaming or the answer is done.
 */
export function progressLine(message: AssistantMessage): string | null {
  if (message.status !== "streaming" || message.text) return null;
  const running = message.tools.filter((t) => t.ok === undefined);
  if (running.length) return `${running.map((t) => describeTool(t.name, t.arguments)).join(" · ")}…`;
  if (message.reasoning) return latestReasoning(message.reasoning);
  const last = message.tools.at(-1);
  if (last) return `${describeTool(last.name, last.arguments)}: done. Writing the answer…`;
  return "Working out which analysis to run…";
}
