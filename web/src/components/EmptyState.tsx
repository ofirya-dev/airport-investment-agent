import { ArrowUpRight } from "lucide-react";
import { STROKE } from "@/lib/utils";

export const EXAMPLE_QUESTIONS = [
  "Which New England airports are strong candidates for terminal expansion?",
  "Compare LA and Santa Ana congestion",
  "Long-haul share out of Anchorage",
  "Unmet demand at SFO and why",
];

export function ExampleChips({
  onPick,
  disabled,
  questions = EXAMPLE_QUESTIONS,
  label = "Example questions",
}: {
  onPick: (q: string) => void;
  disabled?: boolean;
  questions?: readonly string[];
  label?: string;
}) {
  return (
    <ul className="flex flex-wrap justify-center gap-2" aria-label={label}>
      {questions.map((q) => (
        <li key={q}>
          <button
            type="button"
            disabled={disabled}
            onClick={() => onPick(q)}
            className="group inline-flex items-center gap-1.5 rounded-full border border-border bg-card/80 px-3.5 py-2 text-left text-[0.8125rem] font-medium text-foreground shadow-xs transition-colors outline-none hover:border-border-strong hover:bg-card focus-visible:ring-[3px] focus-visible:ring-ring/40 disabled:opacity-50"
          >
            {q}
            <ArrowUpRight
              className="size-3.5 text-muted-foreground transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5"
              strokeWidth={STROKE.medium}
              aria-hidden="true"
            />
          </button>
        </li>
      ))}
    </ul>
  );
}

export function EmptyState({ onPick }: { onPick: (q: string) => void }) {
  return (
    <div className="mx-auto flex max-w-2xl flex-col items-center gap-6 px-4 pt-[12vh] pb-8 text-center">
      <div className="space-y-3">
        <h1 className="text-[1.75rem] leading-tight font-semibold tracking-tight text-balance sm:text-[2rem]">
          Where would a new terminal pay off?
        </h1>
        <p className="mx-auto max-w-lg text-[0.9375rem] text-pretty text-muted-foreground">
          Ask about US airports. Every number comes from deterministic analysis of public BTS, DOT and
          FAA data; the assistant explains it, and the trace shows what ran.
        </p>
      </div>
      <ExampleChips onPick={onPick} />
    </div>
  );
}
