import { Card, CardDescription, CardHeader, CardInner, CardTitle } from "@/components/ui/card";
import type { LongHaul } from "@/lib/results";
import { num, pct } from "@/lib/utils";
import { Notes } from "./Notes";

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-[14px] border border-border bg-card px-3.5 py-2.5">
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="mt-0.5 text-lg font-semibold tracking-tight tabular-nums">{value}</p>
      {hint && <p className="text-[0.6875rem] leading-4 text-muted-foreground">{hint}</p>}
    </div>
  );
}

export function LongHaulCard({ data }: { data: LongHaul }) {
  const direct = data.method?.startsWith("direct") ?? false;
  const maxFlights = Math.max(1, ...data.top_long_routes.map((r) => r.flights));
  return (
    <Card>
      <CardHeader>
        <div>
          <CardTitle>Long-haul departures from {data.airport}</CardTitle>
          <CardDescription>Stage length of at least {num(data.threshold_mi)} miles</CardDescription>
        </div>
      </CardHeader>
      <div className="grid gap-1.5 pb-1.5 sm:grid-cols-[1.3fr_1fr_1fr]">
        <div className="stat-hero rounded-[14px] border border-border px-4 py-3">
          <p className="text-xs font-medium text-accent-foreground">
            {direct ? "All departures, counted by route" : "All departures, estimate"}
          </p>
          <p className="text-4xl font-semibold tracking-tight text-accent-foreground tabular-nums">
            {pct(direct ? data.all_departures_share ?? null : data.combined_estimate_share)}
          </p>
          <p className="text-[0.6875rem] text-accent-foreground/80">
            {direct
              ? `T-100 segments, all carriers incl. cargo, of ${num(data.all_carrier_departures)} departures`
              : `Domestic long-haul plus international flights, over ${num(data.all_carrier_departures)} departures`}
          </p>
        </div>
        <Stat
          label="Domestic share (reporting carriers)"
          value={pct(data.domestic_long_haul_share)}
          hint={`${num(data.domestic_long_haul_flights)} of ${num(data.domestic_flights)} flights`}
        />
        <Stat
          label="International departures"
          value={num(data.international_departures)}
          hint={`avg ${num(data.international_avg_distance_mi)} mi · ${num(data.passengers_per_departure, 1)} passengers/departure`}
        />
      </div>
      {data.top_long_routes.length > 0 && (
        <CardInner>
          <p className="mb-2 text-xs font-medium text-muted-foreground">Longest domestic routes</p>
          <ul className="space-y-1.5">
            {data.top_long_routes.map((r) => (
              <li key={r.dest} className="grid grid-cols-[3rem_5.5rem_1fr_4.5rem] items-center gap-2 text-sm">
                <span className="font-mono font-semibold">{r.dest}</span>
                <span className="text-muted-foreground tabular-nums">{num(r.distance_mi)} mi</span>
                <span className="h-1.5 overflow-hidden rounded-full bg-muted" aria-hidden="true">
                  <span className="score-bar block h-full rounded-full" style={{ width: `${(r.flights / maxFlights) * 100}%` }} />
                </span>
                <span className="text-right text-muted-foreground tabular-nums">{num(r.flights)} flights</span>
              </li>
            ))}
          </ul>
        </CardInner>
      )}
      <Notes period={data.period} assumptions={data.assumptions} caveats={data.caveats} />
    </Card>
  );
}
