import { AlertCircle, Check, Loader2, Wrench } from "lucide-react";
import { type ReactNode, useRef } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { SpeechHighlight } from "@/components/SpeechHighlight";
import type { AssistantMessage, ChatMessage, ToolRun } from "@/lib/types";
import { STROKE, cn } from "@/lib/utils";

function ToolChip({ run }: { run: ToolRun }) {
  const pending = run.ok === undefined;
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border border-border bg-card px-2.5 py-1 font-mono text-[0.6875rem]",
        run.ok === false && "text-destructive",
      )}
    >
      {pending ? (
        <Loader2 className="size-3 animate-spin" strokeWidth={STROKE.medium} aria-hidden="true" />
      ) : run.ok ? (
        <Check className="size-3 text-success" strokeWidth={STROKE.semibold} aria-hidden="true" />
      ) : (
        <AlertCircle className="size-3" strokeWidth={STROKE.medium} aria-hidden="true" />
      )}
      {run.name}
      <span className="sr-only">{pending ? "running" : run.ok ? "done" : "failed"}</span>
    </span>
  );
}

export function AssistantView({
  message,
  reading = null,
  children,
}: {
  message: AssistantMessage;
  /** The sentence of this answer being read aloud, if any. */
  reading?: string | null;
  children?: ReactNode;
}) {
  const prose = useRef<HTMLDivElement>(null);
  const thinking = message.status === "streaming" && !message.text && message.tools.length === 0;
  return (
    <article className="space-y-3" aria-busy={message.status === "streaming"}>
      {message.tools.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5" aria-label="Tools used">
          <Wrench className="size-3.5 text-muted-foreground" strokeWidth={STROKE.regular} aria-hidden="true" />
          {message.tools.map((run) => (
            <ToolChip key={run.id} run={run} />
          ))}
        </div>
      )}
      {thinking && (
        <p className="flex items-center gap-2 text-sm text-muted-foreground">
          <Loader2 className="size-4 animate-spin" strokeWidth={STROKE.regular} aria-hidden="true" />
          Thinking…
        </p>
      )}
      {message.text && (
        <div ref={prose} className="prose-chat relative isolate">
          <Markdown remarkPlugins={[remarkGfm]}>{message.text}</Markdown>
          <SpeechHighlight target={prose} sentence={reading} />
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
      {children}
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
  reading,
  renderExtras,
}: {
  messages: ChatMessage[];
  /** Which answer is being read aloud and the sentence being heard. */
  reading?: { messageId: string | null; sentence: string | null };
  renderExtras?: (message: AssistantMessage) => ReactNode;
}) {
  return (
    <ol className="space-y-8" aria-label="Conversation">
      {messages.map((m) => (
        <li key={m.id}>
          {m.role === "user" ? (
            <UserView text={m.text} />
          ) : (
            <AssistantView message={m} reading={reading?.messageId === m.id ? reading.sentence : null}>
              {renderExtras?.(m)}
            </AssistantView>
          )}
        </li>
      ))}
    </ol>
  );
}
