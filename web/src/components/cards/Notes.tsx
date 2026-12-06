import { ChevronRight, Info } from "lucide-react";
import { STROKE } from "@/lib/utils";

/** Period, method, assumptions and caveats: what an analyst needs to trust the numbers. */
export function Notes({
  period,
  method,
  assumptions = [],
  caveats = [],
}: {
  period: string;
  method?: string;
  assumptions?: string[];
  caveats?: string[];
}) {
  const count = assumptions.length + caveats.length + (method ? 1 : 0);
  return (
    <details className="group px-3 pt-2.5 pb-1.5 text-xs text-muted-foreground">
      <summary className="flex cursor-pointer list-none items-center gap-1.5 rounded-md outline-none select-none hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring/40 [&::-webkit-details-marker]:hidden">
        <ChevronRight
          className="size-3.5 transition-transform group-open:rotate-90"
          strokeWidth={STROKE.medium}
          aria-hidden="true"
        />
        <span>{period}</span>
        {count > 0 && <span className="text-muted-foreground/80">· method, assumptions and caveats ({count})</span>}
      </summary>
      <div className="mt-2 space-y-2 pl-5 leading-5">
        {method && <p>{method}</p>}
        {assumptions.length > 0 && (
          <ul className="space-y-1">
            {assumptions.map((a) => (
              <li key={a} className="flex gap-1.5">
                <Info className="mt-0.5 size-3 shrink-0" strokeWidth={STROKE.regular} aria-hidden="true" />
                <span>
                  <span className="font-medium text-foreground/80">Assumption: </span>
                  {a}
                </span>
              </li>
            ))}
          </ul>
        )}
        {caveats.length > 0 && (
          <ul className="space-y-1">
            {caveats.map((c) => (
              <li key={c} className="flex gap-1.5">
                <Info className="mt-0.5 size-3 shrink-0" strokeWidth={STROKE.regular} aria-hidden="true" />
                <span>
                  <span className="font-medium text-foreground/80">Caveat: </span>
                  {c}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </details>
  );
}
