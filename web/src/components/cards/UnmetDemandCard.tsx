import { Bar, CartesianGrid, Cell, ComposedChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Card, CardDescription, CardHeader, CardInner, CardTitle } from "@/components/ui/card";
import { type UnmetDemand, formatMetric, label } from "@/lib/results";
import { num, pct } from "@/lib/utils";
import { Notes } from "./Notes";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const monthLabel = (iso: string) => {
  const [y, m] = iso.split("-");
  return `${MONTHS[Number(m) - 1] ?? m} ${y?.slice(2)}`;
};

export function UnmetDemandCard({ data }: { data: UnmetDemand }) {
  const target = data.target_load_factor * 100;
  const rows = data.months.map((m) => ({
    month: monthLabel(m.month),
    lf: m.load_factor == null ? null : Number((m.load_factor * 100).toFixed(1)),
    shortfall: m.seat_shortfall,
  }));
  const low = Math.min(target, ...rows.map((r) => r.lf ?? target));
  const floor = Math.max(0, Math.floor((low - 6) / 5) * 5);
  const step = 100 - floor > 30 ? 10 : 5;
  const ticks = Array.from({ length: Math.floor((100 - floor) / step) + 1 }, (_, i) => floor + i * step);

  return (
    <Card>
      <CardHeader>
        <div>
          <CardTitle>
            Unmet demand at {data.airport} <span className="font-normal text-muted-foreground">{data.name}</span>
          </CardTitle>
          <CardDescription>Monthly load factor against an assumed {pct(data.target_load_factor, 0)} target. Rejected demand is not observable</CardDescription>
        </div>
      </CardHeader>
      <div className="grid grid-cols-3 gap-1.5 pb-1.5">
        {[
          ["Headroom deficit", num(data.seat_shortfall_t12m), "seats above target, trailing 12 months"],
          ["Equivalent departures", num(data.extra_departures_t12m), `at ${num(data.seats_per_departure)} seats each`],
          ["Load factor T12M", pct(data.load_factor_t12m), `${data.months_above_target} of ${data.months.length} months above target`],
        ].map(([k, v, hint]) => (
          <div key={k} className="rounded-[14px] border border-border bg-card px-3.5 py-2.5">
            <p className="text-xs text-muted-foreground">{k}</p>
            <p className="mt-0.5 text-lg font-semibold tracking-tight tabular-nums">{v}</p>
            <p className="text-[0.6875rem] leading-4 text-muted-foreground">{hint}</p>
          </div>
        ))}
      </div>
      <CardInner className="px-2 pt-3 pb-1">
        <div className="h-56" role="img" aria-label={`Monthly load factor at ${data.airport} compared with the target`}>
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={rows} margin={{ top: 8, right: 12, bottom: 0, left: -16 }}>
              <CartesianGrid vertical={false} stroke="rgb(15 23 42 / 0.08)" />
              <XAxis dataKey="month" tickLine={false} axisLine={false} tick={{ fontSize: 11, fill: "var(--muted-foreground)" }} />
              <YAxis domain={[floor, 100]} ticks={ticks} tickLine={false} axisLine={false} unit="%" tick={{ fontSize: 11, fill: "var(--muted-foreground)" }} />
              <Tooltip
                cursor={{ fill: "rgb(15 23 42 / 0.04)" }}
                contentStyle={{ borderRadius: 12, border: "1px solid rgb(15 23 42 / 0.1)", fontSize: 12 }}
                formatter={(value, _name, item) => {
                  const shortfall = (item.payload as { shortfall: number }).shortfall;
                  return [`${String(value)}%${shortfall > 0 ? ` · ${num(shortfall)} seats short` : ""}`, "Load factor"];
                }}
              />
              <Bar dataKey="lf" radius={[5, 5, 0, 0]} maxBarSize={26}>
                {rows.map((r) => (
                  <Cell key={r.month} fill={r.lf != null && r.lf > target ? "var(--chart-4)" : "var(--chart-1)"} />
                ))}
              </Bar>
              <ReferenceLine
                y={target}
                stroke="var(--chart-3)"
                strokeDasharray="5 4"
                strokeWidth={1.5}
                label={{ value: `Target ${target.toFixed(0)}%`, position: "insideTopRight", fontSize: 11, fill: "var(--warning-foreground)" }}
              />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      </CardInner>
      {data.evidence.length > 0 && (
        <CardInner className="mt-1.5">
          <p className="mb-2 text-xs font-medium text-muted-foreground">Why: evidence, as national percentiles</p>
          <ul className="space-y-2">
            {data.evidence.map((e) => (
              <li key={e.signal} className="grid grid-cols-[8.5rem_4.5rem_1fr] items-center gap-x-3 gap-y-0.5 text-sm sm:grid-cols-[9rem_4.5rem_6rem_1fr]">
                <span className="font-medium">{label(e.signal)}</span>
                <span className="text-muted-foreground tabular-nums">{formatMetric(e.signal, e.value)}</span>
                <span
                  className="h-1.5 overflow-hidden rounded-full bg-muted"
                  role="meter"
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-valuenow={e.percentile == null ? undefined : Math.round(e.percentile * 100)}
                  aria-label={`${label(e.signal)} percentile`}
                >
                  <span className="score-bar block h-full rounded-full" style={{ width: `${(e.percentile ?? 0) * 100}%` }} />
                </span>
                <span className="col-span-3 text-xs text-muted-foreground sm:col-span-1">
                  {e.percentile == null ? "" : `P${Math.round(e.percentile * 100)} · `}
                  {e.reading}
                </span>
              </li>
            ))}
          </ul>
        </CardInner>
      )}
      <Notes period={data.period} assumptions={data.assumptions} caveats={data.caveats} />
    </Card>
  );
}
