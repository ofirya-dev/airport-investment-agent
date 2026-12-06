import { classify } from "./results";
import type { AssistantMessage } from "./types";

/**
 * Follow-up questions that build on an answer, made from its tool results (no model call, so they
 * are free and always within what the tools can answer). Empty if the answer used no tools.
 */
export function followUps(message: AssistantMessage): string[] {
  const out: string[] = [];
  for (const run of [...message.tools].reverse()) {
    const view = classify(run.result);
    if (!view) continue;
    switch (view.kind) {
      case "ranking": {
        const [first, second] = view.data.scores;
        if (first) out.push(`Why does ${first.airport} rank first?`);
        if (first && second) out.push(`Compare congestion at ${first.airport} and ${second.airport}`);
        out.push("Rank again with growth weighted 40%");
        if (first) out.push(`What is the unmet demand at ${first.airport}?`);
        break;
      }
      case "congestion": {
        const ranked = [...view.data.airports].sort((a, b) => (b.index ?? 0) - (a.index ?? 0));
        const [busiest] = ranked;
        if (busiest) out.push(`What is the unmet demand at ${busiest.airport}?`);
        if (ranked.length) out.push(`Live delays at ${ranked.map((a) => a.airport).join(" and ")} now`);
        if (busiest) out.push(`Expansion score for ${busiest.airport} against its region`);
        break;
      }
      case "long_haul": {
        const { airport, threshold_mi } = view.data;
        const other = threshold_mi === 3000 ? 2500 : 3000;
        out.push(`What changes at a ${other.toLocaleString("en-US")}-mile threshold?`);
        out.push(`What is the unmet demand at ${airport}?`);
        out.push(`Show the profile of ${airport}`);
        break;
      }
      case "unmet_demand": {
        const { airport } = view.data;
        out.push("What if the load-factor ceiling were 80%?");
        out.push(`How congested is ${airport} compared with its neighbours?`);
        out.push(`Live delays at ${airport} now`);
        break;
      }
    }
    if (out.length) break; // follow the last analysis in the answer
  }
  return out.slice(0, 4);
}
