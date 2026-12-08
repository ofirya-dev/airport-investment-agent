import { ArrowUpRight, Globe2, type LucideIcon, Timer, TrendingUp, Users } from "lucide-react";
import type { ReactNode } from "react";
import { InfoTip } from "@/components/InfoTip";
import { STROKE } from "@/lib/utils";

export const EXAMPLE_QUESTIONS = [
  "Which New England airports are strong candidates for terminal expansion?",
  "Compare LA and Santa Ana congestion",
  "Long-haul share out of Anchorage",
  "Unmet demand at SFO and why",
] as const;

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

const TERMS = {
  score: (
    <InfoTip term="Expansion score">
      0 to 100. A weighted mix of five signals over the last twelve months, each ranked against US
      airports with 100,000+ passengers: passenger growth (30%), load factor (25%), passengers
      (20%), fare premium (15%) and departures per runway (10%).
    </InfoTip>
  ),
  loadFactor: (
    <InfoTip term="Load factor">
      The share of seats filled: passengers divided by seats. Above about 85%, flights are close to
      full and adding capacity is likely to fill.
    </InfoTip>
  ),
  congestion: (
    <InfoTip term="Congestion index">
      0 to 100. The average national percentile of taxi-out time, departure delay, share of flights
      15+ minutes late, departures per runway and load factor.
    </InfoTip>
  ),
  longHaul: (
    <InfoTip term="Long-haul">
      Flights of 3,000 miles or more (you can ask for another threshold). Domestic flights come from
      BTS On-Time, international departures from BTS T-100.
    </InfoTip>
  ),
  unmet: (
    <InfoTip term="Unmet demand">
      Measured as capacity pressure: the extra seats needed in months when flights ran fuller than
      an assumed 85% load factor. Travellers turned away are not in public data, so this is a proxy,
      not a count or a lower bound of rejected demand.
    </InfoTip>
  ),
} satisfies Record<string, ReactNode>;

const STARTERS: { question: string; icon: LucideIcon; detail: ReactNode }[] = [
  {
    question: EXAMPLE_QUESTIONS[0],
    icon: TrendingUp,
    detail: (
      <>
        Ranks airports by expansion score{TERMS.score} built from growth, load factor{TERMS.loadFactor} and more.
      </>
    ),
  },
  {
    question: EXAMPLE_QUESTIONS[1],
    icon: Timer,
    detail: <>Compares LAX and SNA on a congestion index{TERMS.congestion} of delays, taxi times and runway use.</>,
  },
  {
    question: EXAMPLE_QUESTIONS[2],
    icon: Globe2,
    detail: <>The share of departures that are long-haul{TERMS.longHaul}, domestic and international.</>,
  },
  {
    question: EXAMPLE_QUESTIONS[3],
    icon: Users,
    detail: <>Estimates unmet demand{TERMS.unmet} from months when flights ran full, and explains why.</>,
  },
];

/** A question to start with: the whole card is the button; the (i) icons sit above it. */
function StarterCard({ question, icon: Icon, detail, onPick }: (typeof STARTERS)[number] & { onPick: (q: string) => void }) {
  return (
    <li className="group relative flex gap-3 rounded-[16px] border border-border bg-card/80 p-4 text-left shadow-xs transition-colors hover:border-border-strong hover:bg-card has-[button:focus-visible]:ring-[3px] has-[button:focus-visible]:ring-ring/40">
      <span className="grid size-9 shrink-0 place-items-center rounded-[10px] bg-accent text-accent-foreground">
        <Icon className="size-[18px]" strokeWidth={STROKE.medium} aria-hidden="true" />
      </span>
      <div className="min-w-0 flex-1 space-y-1">
        <button
          type="button"
          onClick={() => onPick(question)}
          className="text-left text-[0.9375rem] leading-snug font-semibold text-foreground outline-none after:absolute after:inset-0 after:rounded-[16px]"
        >
          {question}
        </button>
        <p className="text-[0.8125rem] leading-5 text-muted-foreground [&_button]:ml-0.5 [&_button]:inline-grid [&_button]:align-[-4px]">
          {detail}
        </p>
      </div>
      <ArrowUpRight
        className="size-4 shrink-0 text-muted-foreground transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5"
        strokeWidth={STROKE.medium}
        aria-hidden="true"
      />
    </li>
  );
}

export function EmptyState({ onPick }: { onPick: (q: string) => void }) {
  return (
    <div className="mx-auto flex max-w-3xl flex-col items-center gap-7 px-4 pt-[5vh] pb-8 text-center">
      <img
        src="/art/hero.webp"
        alt=""
        width={1200}
        height={800}
        className="hero-art -mb-4 h-auto max-h-[26dvh] w-auto max-w-full"
      />
      <div className="space-y-3">
        <h1 className="text-[1.75rem] leading-tight font-semibold tracking-tight text-balance sm:text-[2rem]">
          Where would a new terminal pay off?
        </h1>
        <p className="mx-auto max-w-lg text-[0.9375rem] text-pretty text-muted-foreground">
          Ask about US airports in your own words, or start with one of these. Every number comes from
          public BTS, DOT and FAA data, computed the same way each time; the assistant explains it.
        </p>
      </div>
      <ul className="grid w-full gap-3 sm:grid-cols-2" aria-label="Questions to start with">
        {STARTERS.map((starter) => (
          <StarterCard key={starter.question} {...starter} onPick={onPick} />
        ))}
      </ul>
      <p className="text-xs text-muted-foreground">
        Follow-up questions stay in the same conversation. Each new question starts its own.
      </p>
    </div>
  );
}
