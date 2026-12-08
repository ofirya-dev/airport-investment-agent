import { ChevronDown, CircleCheck, CircleX, ListTree, ShieldCheck, TriangleAlert } from "lucide-react";
import { Collapsible } from "radix-ui";
import { useState } from "react";
import type { AssistantMessage } from "@/lib/types";
import { STROKE, cn, num } from "@/lib/utils";

const seconds = (ms: number) => (ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`);

/** Shown outside the collapsible on purpose: an ungrounded number must not hide behind a click. */
export function GroundingNotice({ message }: { message: AssistantMessage }) {
  const g = message.grounding;
  if (!g) return null;
  const fromUser = g.user_supplied_numbers ?? [];
  if (g.ok) {
    const verified = g.checked_numbers - fromUser.length;
    return (
      <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
        <ShieldCheck className="size-3.5 text-success" strokeWidth={STROKE.medium} aria-hidden="true" />
        {fromUser.length === 0 ? (
          <>Grounded: all {g.checked_numbers} numbers in the answer appear in tool output.</>
        ) : (
          <>
            Grounded: {verified} of {g.checked_numbers} numbers appear in tool output;{" "}
            <span className="font-mono">{fromUser.join(", ")}</span> came from your message and are not
            verified.
          </>
        )}
      </p>
    );
  }
  return (
    <div
      role="alert"
      className="flex items-start gap-2 rounded-[12px] border border-warning/40 bg-warning-surface px-3 py-2 text-sm text-warning-foreground"
    >
      <TriangleAlert className="mt-0.5 size-4 shrink-0" strokeWidth={STROKE.medium} aria-hidden="true" />
      <p>
        <span className="font-semibold">Check these numbers.</span> {g.unsupported_numbers.length} of{" "}
        {g.checked_numbers} numbers were not found in the tool output:{" "}
        <span className="font-mono">{g.unsupported_numbers.join(", ")}</span>
      </p>
    </div>
  );
}

export function TracePanel({ message }: { message: AssistantMessage }) {
  const [open, setOpen] = useState(false);
  const t = message.trace;
  if (!t && message.tools.length === 0) return null;

  const summary = [
    `${message.tools.length} tool ${message.tools.length === 1 ? "call" : "calls"}`,
    t && seconds(t.latency_ms),
    t && `${num(t.input_tokens + t.output_tokens)} tokens`,
    t?.cost_usd != null && `$${t.cost_usd.toFixed(4)}`,
  ].filter(Boolean);

  return (
    <Collapsible.Root open={open} onOpenChange={setOpen} className="rounded-[16px] border border-border bg-card/60 p-1">
      <Collapsible.Trigger className="flex w-full items-center gap-2 rounded-[12px] px-3 py-2 text-left text-xs text-muted-foreground transition-colors outline-none hover:bg-muted hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring/40">
        <ListTree className="size-3.5" strokeWidth={STROKE.medium} aria-hidden="true" />
        <span className="font-medium text-foreground">How I got this</span>
        <span className="truncate">{summary.join(" · ")}</span>
        <ChevronDown
          className={cn("ml-auto size-3.5 shrink-0 transition-transform", open && "rotate-180")}
          strokeWidth={STROKE.medium}
          aria-hidden="true"
        />
      </Collapsible.Trigger>
      <Collapsible.Content className="space-y-1 px-1 pt-1 pb-1">
        {t && (
          <dl className="grid grid-cols-2 gap-x-4 gap-y-1 rounded-[12px] bg-muted/60 px-3 py-2 text-xs sm:grid-cols-4">
            {[
              ["Model", t.model],
              ["Steps", String(t.steps)],
              ["Tokens in / out", `${num(t.input_tokens)} / ${num(t.output_tokens)}`],
              ["Cost", t.cost_usd == null ? "n/a" : `$${t.cost_usd.toFixed(4)}`],
              ["Latency", seconds(t.latency_ms)],
              ["Turn", t.turn_id],
            ].map(([k, v]) => (
              <div key={k} className="min-w-0">
                <dt className="text-muted-foreground">{k}</dt>
                <dd className="truncate font-mono text-foreground" title={v}>
                  {v}
                </dd>
              </div>
            ))}
          </dl>
        )}
        <ol className="space-y-1" aria-label="Tool calls">
          {message.tools.map((run, i) => (
            <li key={run.id} className="rounded-[12px] border border-border bg-card px-3 py-2 text-xs">
              <div className="flex items-center gap-2">
                <span className="text-muted-foreground tabular-nums">{i + 1}.</span>
                {run.ok === false ? (
                  <CircleX className="size-3.5 text-destructive" strokeWidth={STROKE.medium} aria-label="failed" />
                ) : (
                  <CircleCheck className="size-3.5 text-success" strokeWidth={STROKE.medium} aria-label="succeeded" />
                )}
                <span className="font-mono font-semibold">{run.name}</span>
                {run.durationMs != null && (
                  <span className="ml-auto text-muted-foreground tabular-nums">{seconds(run.durationMs)}</span>
                )}
              </div>
              <pre className="mt-1.5 overflow-x-auto rounded-[8px] bg-muted/70 px-2 py-1.5 font-mono text-[0.6875rem] leading-4">
                {JSON.stringify(run.arguments, null, 2)}
              </pre>
              {run.error && <p className="mt-1 text-destructive">{run.error}</p>}
              {run.result && (
                <details className="mt-1">
                  <summary className="cursor-pointer text-muted-foreground hover:text-foreground">Raw result</summary>
                  <pre className="mt-1 max-h-64 overflow-auto rounded-[8px] bg-muted/70 px-2 py-1.5 font-mono text-[0.6875rem] leading-4">
                    {JSON.stringify(run.result, null, 2)}
                  </pre>
                </details>
              )}
            </li>
          ))}
        </ol>
      </Collapsible.Content>
    </Collapsible.Root>
  );
}
