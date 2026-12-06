import { AlertCircle, Check, ChevronRight, Loader2 } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { usePaced, useTypewriter } from "@/hooks/useTypewriter";
import { type WorkStep, workSteps } from "@/lib/progress";
import type { AssistantMessage, ChatMessage } from "@/lib/types";
import { STROKE, cn } from "@/lib/utils";

/** Each step of the work stays on screen at least this long, so it can be read. */
const STEP_DWELL_MS = 900;

function StepIcon({ state }: { state: WorkStep["state"] }) {
  if (state === "running")
    return <Loader2 className="size-3.5 animate-spin text-primary" strokeWidth={STROKE.medium} aria-hidden="true" />;
  if (state === "failed")
    return <AlertCircle className="size-3.5 text-destructive" strokeWidth={STROKE.medium} aria-hidden="true" />;
  return <Check className="size-3.5 text-success" strokeWidth={STROKE.semibold} aria-hidden="true" />;
}

/**
 * How the answer is being worked out, step by step, while it is: open and growing during the
 * answer, then folded into one line that can be opened again.
 */
function WorkSteps({ steps, open, seconds }: { steps: WorkStep[]; open: boolean; seconds: number | null }) {
  const [userOpen, setUserOpen] = useState<boolean | null>(null);
  const isOpen = open || userOpen === true;
  const summary = `Worked through ${steps.length} step${steps.length === 1 ? "" : "s"}${seconds ? ` in ${seconds.toFixed(1)} s` : ""}`;
  return (
    <div className="rounded-[14px] border border-border bg-card/60 px-3 py-2 text-[0.8125rem]">
      <button
        type="button"
        onClick={() => setUserOpen(!isOpen)}
        disabled={open}
        aria-expanded={isOpen}
        className="flex w-full items-center gap-1.5 text-left text-muted-foreground outline-none hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring/40 disabled:cursor-default disabled:hover:text-muted-foreground"
      >
        <ChevronRight
          className={cn("size-3.5 transition-transform", isOpen && "rotate-90")}
          strokeWidth={STROKE.medium}
          aria-hidden="true"
        />
        <span className="font-medium">{open ? "Working on it" : summary}</span>
      </button>
      {isOpen && (
        <ol className="mt-1.5 space-y-1.5 pb-0.5 pl-1" aria-live="polite">
          {steps.map((step) => (
            <li key={step.key} className="work-step flex gap-2">
              <span className="mt-0.5 grid size-4 shrink-0 place-items-center">
                <StepIcon state={step.state} />
              </span>
              <span className="min-w-0">
                <span className={cn(step.state === "running" ? "text-foreground" : "text-muted-foreground")}>
                  {step.label}
                  {step.state === "running" && "…"}
                </span>
                {step.detail && (
                  <span
                    className={cn(
                      "block text-xs leading-5 text-muted-foreground/80",
                      /^[a-z_]+$/.test(step.detail) && "font-mono text-[0.6875rem]", // a tool's name
                    )}
                  >
                    {step.detail}
                  </span>
                )}
              </span>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

interface AssistantViewProps {
  message: AssistantMessage;
  /** Show the rest of the answer at once instead of printing it. */
  skip?: boolean;
  /** Told whenever the answer starts or finishes being worked on and printed. */
  onWorking?: (messageId: string, working: boolean) => void;
  children?: ReactNode;
}

export function AssistantView({ message, skip = false, onWorking, children }: AssistantViewProps) {
  const steps = workSteps(message);
  const visible = usePaced(steps.length, STEP_DWELL_MS, skip);
  const shownSteps = steps.slice(0, visible);
  // The answer starts printing once every step so far has had its moment on screen.
  const { shown, done } = useTypewriter(message.text, visible < steps.length, skip);
  const working = message.status === "streaming" || !done || visible < steps.length;
  useEffect(() => onWorking?.(message.id, working), [message.id, working, onWorking]);
  const seconds = message.trace ? message.trace.latency_ms / 1000 : null;
  return (
    <article className="space-y-3" aria-busy={working}>
      <WorkSteps steps={shownSteps} open={working} seconds={seconds} />
      {shown && (
        <div className="prose-chat">
          <Markdown remarkPlugins={[remarkGfm]}>{shown}</Markdown>
        </div>
      )}
      {message.status === "error" && (
        <p
          role="alert"
          className="flex items-start gap-2 rounded-[12px] bg-destructive/8 px-3 py-2 text-sm text-destructive"
        >
          <AlertCircle className="mt-0.5 size-4 shrink-0" strokeWidth={STROKE.regular} aria-hidden="true" />
          {message.error ?? "Something went wrong."}
        </p>
      )}
      {/* Cards, listen and copy appear once the answer has finished printing. */}
      {!working && children}
    </article>
  );
}

export function UserView({ text }: { text: string }) {
  return (
    <div className="flex justify-end">
      <p className="max-w-[85%] rounded-[18px] rounded-br-[6px] bg-primary px-4 py-2.5 text-[0.9375rem] leading-6 whitespace-pre-wrap text-primary-foreground shadow-sm">
        {text}
      </p>
    </div>
  );
}

export function MessageList({
  messages,
  renderExtras,
  skipped,
  onWorking,
}: {
  messages: ChatMessage[];
  renderExtras?: (message: AssistantMessage) => ReactNode;
  skipped?: ReadonlySet<string>;
  onWorking?: AssistantViewProps["onWorking"];
}) {
  return (
    <ol className="space-y-8" aria-label="Conversation">
      {messages.map((m) => (
        <li key={m.id}>
          {m.role === "user" ? (
            <UserView text={m.text} />
          ) : (
            <AssistantView message={m} skip={skipped?.has(m.id)} onWorking={onWorking}>
              {renderExtras?.(m)}
            </AssistantView>
          )}
        </li>
      ))}
    </ol>
  );
}
