import { ShieldCheck, TriangleAlert } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Card, CardDescription, CardHeader, CardInner, CardTitle } from "@/components/ui/card";
import { type FeasibilityStatus, type Ranking, formatMetric, label } from "@/lib/results";
import { STROKE } from "@/lib/utils";
import { Notes } from "./Notes";

/** Percentile cell: tint strength follows the percentile, mixed in OKLCH. */
function PercentileCell({ percentile, imputed, title }: { percentile: number; imputed: boolean; title: string }) {
  const p = Math.round(percentile * 100);
  return (
    <td className="px-1.5 py-2 text-center">
      <span
        title={title}
        className="inline-flex min-w-11 justify-center rounded-[8px] px-1.5 py-1 font-mono text-xs tabular-nums"
        style={{
          background: `color-mix(in oklch, var(--chart-1) ${Math.round(percentile * 38)}%, var(--muted))`,
          color: percentile > 0.7 ? "var(--accent-foreground)" : "var(--foreground)",
        }}
      >
        {p}
        {imputed && <span aria-label="unavailable, treated as median">*</span>}
      </span>
    </td>
  );
}

const FIT_LABEL: Record<FeasibilityStatus, string> = {
  investigate_terminal_expansion: "Terminal candidate",
  potential_airfield_constraint: "Airfield may bind",
  weak_demand_signal: "Weak demand",
  insufficient_evidence: "Unclear",
};

export function RankingCard({ data }: { data: Ranking }) {
  const columns = Object.keys(data.weights);
  const excludedSample = data.excluded_sample ?? [];
  const excludedCount = data.excluded_count ?? excludedSample.length;
  const anyImputed = data.scores.some((s) => s.components.some((c) => c.imputed));
  const nearTie = data.robustness.near_tie ?? [];
  const fitOrder = data.terminal_fit_order ?? [];
  const showFit = data.scores.some((s) => s.feasibility_status);
  const showRevenue = data.scores.some((s) => s.revenue_per_enplanement != null);
  const leaders = Object.entries(data.robustness.leaders ?? {})
    .map(([airport, n]) => `${airport} ${n}`)
    .join(", ");
  return (
    <Card>
      <CardHeader>
        <div>
          <CardTitle>Expansion-opportunity ranking</CardTitle>
          <CardDescription>Score 0-100; columns are national percentiles (higher = more pressure)</CardDescription>
        </div>
        {data.robustness.stable ? (
          <Badge variant="success">
            <ShieldCheck strokeWidth={STROKE.semibold} aria-hidden="true" />
            Top {data.robustness.top_n} order holds at ±10 pt weights
          </Badge>
        ) : (
          <Badge variant="warning">
            <TriangleAlert strokeWidth={STROKE.semibold} aria-hidden="true" />
            {nearTie.length > 1 ? `Near tie: ${nearTie.join(", ")}` : "Order depends on weights"}
          </Badge>
        )}
      </CardHeader>
      <CardInner className="overflow-x-auto px-2 py-1">
        <table className="w-full min-w-[640px] text-sm">
          <caption className="sr-only">Airports ranked by expansion-opportunity score</caption>
          <thead>
            <tr className="border-b border-border text-xs text-muted-foreground">
              <th scope="col" className="w-8 px-1.5 py-2 text-left font-medium">#</th>
              <th scope="col" className="px-1.5 py-2 text-left font-medium">Airport</th>
              <th scope="col" className="w-44 px-1.5 py-2 text-left font-medium">Score</th>
              {showFit && (
                <th scope="col" className="px-1.5 py-2 text-left font-medium" title="Feasibility screen, beside the score">
                  Terminal fit
                </th>
              )}
              {showRevenue && (
                <th scope="col" className="px-1.5 py-2 text-right font-medium" title="Operating revenue per enplanement, whole airport, FAA Form 127">
                  Revenue/pax
                </th>
              )}
              {columns.map((c) => (
                <th key={c} scope="col" className="px-1.5 py-2 text-center font-medium">
                  {label(c)}
                  <span className="block font-normal text-muted-foreground/80">{Math.round((data.weights[c] ?? 0) * 100)}%</span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.scores.map((s) => (
              <tr key={s.airport} className="border-b border-border last:border-0">
                <td className="px-1.5 py-2 font-mono text-xs text-muted-foreground tabular-nums">{s.rank}</td>
                <th scope="row" className="px-1.5 py-2 text-left font-normal">
                  <span className="font-mono text-[0.8125rem] font-semibold">{s.airport}</span>
                  <span className="block max-w-56 truncate text-xs text-muted-foreground" title={s.name}>
                    {s.name}
                    {s.hub_class ? ` · ${s.hub_class}` : ""}
                  </span>
                </th>
                <td className="px-1.5 py-2">
                  <div className="flex items-center gap-2">
                    <div
                      className="h-2 flex-1 overflow-hidden rounded-full bg-muted"
                      role="meter"
                      aria-valuemin={0}
                      aria-valuemax={100}
                      aria-valuenow={s.score}
                      aria-label={`${s.airport} score`}
                    >
                      <div className="score-bar h-full rounded-full" style={{ width: `${s.score}%` }} />
                    </div>
                    <span className="w-9 text-right font-mono text-[0.8125rem] font-semibold tabular-nums">
                      {s.score.toFixed(1)}
                    </span>
                  </div>
                  {s.provisional && s.score_lower_bound != null && s.score_upper_bound != null && (
                    <span className="block text-xs text-muted-foreground">
                      provisional, {s.score_lower_bound.toFixed(1)}-{s.score_upper_bound.toFixed(1)}
                    </span>
                  )}
                </td>
                {showFit && (
                  <td className="px-1.5 py-2 text-xs whitespace-nowrap">
                    {s.feasibility_status ? FIT_LABEL[s.feasibility_status] : ""}
                  </td>
                )}
                {showRevenue && (
                  <td className="px-1.5 py-2 text-right font-mono text-xs tabular-nums">
                    {s.revenue_per_enplanement != null ? `$${s.revenue_per_enplanement.toFixed(0)}` : "n/a"}
                    {s.revenue_percentile != null && (
                      <span className="block text-muted-foreground">p{Math.round(s.revenue_percentile * 100)}</span>
                    )}
                  </td>
                )}
                {columns.map((c) => {
                  const comp = s.components.find((x) => x.name === c);
                  return comp ? (
                    <PercentileCell
                      key={c}
                      percentile={comp.percentile}
                      imputed={comp.imputed}
                      title={`${label(comp.metric)}: ${formatMetric(comp.metric, comp.value)} (${comp.points.toFixed(1)} points)`}
                    />
                  ) : (
                    <td key={c} />
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </CardInner>
      {(anyImputed || excludedCount > 0 || leaders || data.robustness.changes.length > 0 || fitOrder.length > 0) && (
        <ul className="space-y-0.5 px-3 pt-2 text-xs text-muted-foreground">
          {fitOrder.length > 0 && (
            <li>
              Terminal-fit order (score unchanged): {fitOrder.join(", ")}
            </li>
          )}
          {data.revenue_note && <li>{data.revenue_note}</li>}
          {data.profitability_note && <li>{data.profitability_note}</li>}
          {anyImputed && <li>* unavailable, treated as the median.</li>}
          {leaders && (
            <li>
              First place across {data.robustness.variants} weight variants: {leaders}
            </li>
          )}
          {data.robustness.changes.map((c) => (
            <li key={c}>{c}</li>
          ))}
          {excludedCount > 0 && (
            <li>
              Excluded {excludedCount}:{" "}
              {excludedSample
                .slice(0, 4)
                .map((e) => `${e.airport} (${e.reason})`)
                .join("; ")}
              {excludedCount > 4 ? ` and ${excludedCount - 4} more` : ""}
            </li>
          )}
        </ul>
      )}
      <Notes period={data.period} method={data.method} assumptions={data.assumptions} caveats={data.caveats} />
    </Card>
  );
}
