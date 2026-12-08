/** One figure in a card's summary row: a label, the value and an optional line of context. */
export function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-[14px] border border-border bg-card px-3.5 py-2.5">
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="mt-0.5 text-lg font-semibold tracking-tight tabular-nums">{value}</p>
      {hint && <p className="text-[0.6875rem] leading-4 text-muted-foreground">{hint}</p>}
    </div>
  );
}
