import { lazy, Suspense } from "react";
import { LongHaulCard } from "@/components/cards/LongHaulCard";
import { RankingCard } from "@/components/cards/RankingCard";
import { classify } from "@/lib/results";
import type { ToolRun } from "@/lib/types";

// The chart cards pull in Recharts; load it only when a chart is first needed.
const CongestionCard = lazy(() =>
  import("@/components/cards/CongestionCard").then((m) => ({ default: m.CongestionCard })),
);
const UnmetDemandCard = lazy(() =>
  import("@/components/cards/UnmetDemandCard").then((m) => ({ default: m.UnmetDemandCard })),
);

const ChartFallback = () => (
  <div className="h-72 animate-pulse rounded-[20px] border border-border bg-card/60" aria-hidden="true" />
);

/** Cards are drawn from the tool output itself, never from the model's prose. */
export function ResultCards({ tools }: { tools: ToolRun[] }) {
  const views = tools
    .filter((t) => t.ok)
    .map((t) => ({ id: t.id, view: classify(t.result) }))
    .filter((v) => v.view !== null);
  if (views.length === 0) return null;
  return (
    <div className="space-y-3">
      <Suspense fallback={<ChartFallback />}>
      {views.map(({ id, view }) => {
        switch (view?.kind) {
          case "ranking":
            return <RankingCard key={id} data={view.data} />;
          case "congestion":
            return <CongestionCard key={id} data={view.data} />;
          case "long_haul":
            return <LongHaulCard key={id} data={view.data} />;
          case "unmet_demand":
            return <UnmetDemandCard key={id} data={view.data} />;
          default:
            return null;
        }
      })}
      </Suspense>
    </div>
  );
}
