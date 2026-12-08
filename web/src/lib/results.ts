/**
 * Shapes of the analytics results the tools return (src/airport_agent/analytics), and a classifier
 * that picks the right card from the shape of a tool result, not from the tool name alone.
 */
import type { JsonObject } from "./types";

interface Notes {
  period: string;
  assumptions?: string[];
  caveats?: string[];
  method?: string;
}

export interface ScoreComponent {
  name: string;
  metric: string;
  value: number | null;
  percentile: number;
  weight: number;
  points: number;
  imputed: boolean;
}

export interface AirportScore {
  rank: number;
  airport: string;
  name: string;
  state: string;
  hub_class: string | null;
  score: number;
  components: ScoreComponent[];
  flags: string[];
  /** Feasibility screen beside the score; absent in results saved before it existed. */
  feasibility_status?: FeasibilityStatus | null;
  provisional?: boolean;
  score_lower_bound?: number | null;
  score_upper_bound?: number | null;
  /** Whole-airport operating revenue per enplanement (FAA Form 127), beside the score. */
  revenue_per_enplanement?: number | null;
  revenue_percentile?: number | null;
}

export type FeasibilityStatus =
  | "investigate_terminal_expansion"
  | "potential_airfield_constraint"
  | "weak_demand_signal"
  | "insufficient_evidence";

export interface Ranking extends Notes {
  scores: AirportScore[];
  /** The tool sends a count and the first few exclusions, to keep the model's context small. */
  excluded_count: number;
  excluded_sample: { airport: string; reason: string }[];
  weights: Record<string, number>;
  robustness: {
    stable: boolean;
    top_n: number;
    changes: string[];
    variants?: number;
    leaders?: Record<string, number>;
    near_tie?: string[];
  };
  terminal_fit_order?: string[];
  profitability_note?: string;
  revenue_note?: string | null;
}

export interface Indicator {
  metric: string;
  description: string;
  value: number | null;
  percentile: number | null;
}

export interface Congestion extends Notes {
  airports: {
    airport: string;
    name: string;
    index: number | null;
    indicators: Indicator[];
    runways: number | null;
    departures_t12m: number | null;
  }[];
  unknown: string[];
}

export interface LongHaul extends Notes {
  airport: string;
  threshold_mi: number;
  domestic_flights: number;
  domestic_long_haul_flights: number;
  domestic_long_haul_share: number | null;
  top_long_routes: { dest: string; distance_mi: number; flights: number }[];
  all_carrier_departures: number;
  international_departures: number;
  international_avg_distance_mi: number | null;
  combined_estimate_share: number | null;
  all_departures_share?: number | null;
  method?: string;
  passengers_per_departure: number | null;
}

export interface UnmetDemand extends Notes {
  airport: string;
  name: string;
  target_load_factor: number;
  load_factor_t12m: number | null;
  months_above_target: number;
  seat_shortfall_t12m: number;
  extra_departures_t12m: number | null;
  seats_per_departure: number | null;
  months: { month: string; passengers: number; seats: number; load_factor: number | null; seat_shortfall: number }[];
  evidence: { signal: string; value: number | null; percentile: number | null; reading: string }[];
}

export type ResultView =
  | { kind: "ranking"; data: Ranking }
  | { kind: "congestion"; data: Congestion }
  | { kind: "long_haul"; data: LongHaul }
  | { kind: "unmet_demand"; data: UnmetDemand };

const isObject = (v: unknown): v is JsonObject => typeof v === "object" && v !== null && !Array.isArray(v);

/** The result itself, a `content` wrapper, and any nested objects one level down. */
function candidates(result: JsonObject): JsonObject[] {
  const out = [result];
  for (const value of Object.values(result)) if (isObject(value)) out.push(value);
  return out;
}

export function classify(result: JsonObject | null | undefined): ResultView | null {
  if (!result) return null;
  for (const o of candidates(result)) {
    if (Array.isArray(o.scores) && isObject(o.weights)) return { kind: "ranking", data: o as unknown as Ranking };
    if (Array.isArray(o.airports) && isObject(o.airports[0]) && Array.isArray(o.airports[0].indicators))
      return { kind: "congestion", data: o as unknown as Congestion };
    if ("domestic_long_haul_share" in o) return { kind: "long_haul", data: o as unknown as LongHaul };
    if (Array.isArray(o.months) && Array.isArray(o.evidence))
      return { kind: "unmet_demand", data: o as unknown as UnmetDemand };
  }
  return null;
}

export const METRIC_LABELS: Record<string, string> = {
  growth: "Growth",
  utilisation: "Utilisation",
  scale: "Scale",
  pricing: "Pricing",
  airfield: "Airfield",
  growth_yoy: "Passenger growth",
  load_factor: "Load factor",
  passengers_t12m: "Passengers (T12M)",
  fare_premium: "Fare premium",
  departures_per_runway: "Departures / runway",
  taxi_out_min: "Taxi-out",
  dep_delay_min: "Departure delay",
  delayed_15_share: "Delayed 15+ min",
};

export const label = (metric: string): string => METRIC_LABELS[metric] ?? metric.replaceAll("_", " ");

export function formatMetric(metric: string, value: number | null | undefined): string {
  if (value == null) return "n/a";
  if (/share|load_factor|premium|growth/.test(metric))
    return `${value > 0 && /premium|growth/.test(metric) ? "+" : ""}${(value * 100).toFixed(1)}%`;
  if (metric.endsWith("_min")) return `${value.toFixed(1)} min`;
  return value.toLocaleString("en-US", { maximumFractionDigits: 0 });
}
