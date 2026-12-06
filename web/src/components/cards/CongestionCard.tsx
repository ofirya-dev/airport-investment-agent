import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Card, CardDescription, CardHeader, CardInner, CardTitle } from "@/components/ui/card";
import { type Congestion, formatMetric, label } from "@/lib/results";
import { Notes } from "./Notes";

const SERIES = ["var(--chart-1)", "var(--chart-2)", "var(--chart-3)", "var(--chart-4)", "var(--chart-5)"];

interface Row {
  metric: string;
  [airport: string]: number | string | null;
}

export function CongestionCard({ data }: { data: Congestion }) {
  const airports = data.airports;
  const metrics = airports[0]?.indicators.map((i) => i.metric) ?? [];
  const rows: Row[] = metrics.map((metric) => {
    const row: Row = { metric: label(metric) };
    for (const a of airports) {
      const ind = a.indicators.find((i) => i.metric === metric);
      row[a.airport] = ind?.percentile == null ? null : Math.round(ind.percentile * 100);
      row[`${a.airport}__raw`] = formatMetric(metric, ind?.value);
    }
    return row;
  });

  return (
    <Card>
      <CardHeader>
        <div>
          <CardTitle>Congestion comparison</CardTitle>
          <CardDescription>Percentile among US airports with 100k+ passengers (higher = more congested)</CardDescription>
        </div>
      </CardHeader>
      <div className="grid grid-cols-2 gap-1.5 px-0 pb-1.5 sm:grid-cols-[repeat(auto-fit,minmax(10rem,1fr))]">
        {airports.map((a, i) => (
          <div key={a.airport} className="rounded-[14px] border border-border bg-card px-3.5 py-2.5">
            <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <span className="size-2 rounded-full" style={{ background: SERIES[i % SERIES.length] }} aria-hidden="true" />
              <span className="font-mono font-semibold text-foreground">{a.airport}</span>
              <span className="truncate" title={a.name}>
                {a.name}
              </span>
            </p>
            <p className="mt-0.5 text-2xl font-semibold tracking-tight tabular-nums">
              {a.index == null ? "n/a" : a.index.toFixed(1)}
              <span className="ml-1 text-xs font-normal text-muted-foreground">/ 100 index</span>
            </p>
          </div>
        ))}
      </div>
      <CardInner className="px-2 pt-3 pb-1">
        <div className="h-64" role="img" aria-label="Grouped bar chart of congestion percentiles by indicator">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={rows} margin={{ top: 4, right: 8, bottom: 0, left: -18 }} barGap={3}>
              <CartesianGrid vertical={false} stroke="rgb(15 23 42 / 0.08)" />
              <XAxis dataKey="metric" tickLine={false} axisLine={false} tick={{ fontSize: 11, fill: "var(--muted-foreground)" }} interval={0} />
              <YAxis domain={[0, 100]} ticks={[0, 25, 50, 75, 100]} tickLine={false} axisLine={false} tick={{ fontSize: 11, fill: "var(--muted-foreground)" }} />
              <Tooltip
                cursor={{ fill: "rgb(15 23 42 / 0.04)" }}
                contentStyle={{ borderRadius: 12, border: "1px solid rgb(15 23 42 / 0.1)", fontSize: 12 }}
                formatter={(value, name, item) => {
                  const raw = (item.payload as Row)[`${String(name)}__raw`];
                  return [`P${String(value)} · ${String(raw)}`, String(name)];
                }}
              />
              <Legend iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 12 }} />
              {airports.map((a, i) => (
                <Bar key={a.airport} dataKey={a.airport} fill={SERIES[i % SERIES.length]} radius={[5, 5, 0, 0]} maxBarSize={28} />
              ))}
            </BarChart>
          </ResponsiveContainer>
        </div>
      </CardInner>
      {data.unknown.length > 0 && (
        <p className="px-3 pt-2 text-xs text-destructive">Not found in the snapshot: {data.unknown.join(", ")}</p>
      )}
      <Notes period={data.period} method={data.method} caveats={data.caveats} />
    </Card>
  );
}
