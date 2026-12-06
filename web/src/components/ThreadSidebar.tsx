import { Loader2, MessageSquare, SquarePen, Trash2, X } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import type { Thread } from "@/hooks/useThreads";
import { STROKE, cn } from "@/lib/utils";

function when(ms: number): string {
  const minutes = Math.round((Date.now() - ms) / 60_000);
  if (minutes < 1) return "now";
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h`;
  return new Date(ms).toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

function ThreadItem({
  thread,
  active,
  onSelect,
  onRemove,
}: {
  thread: Thread;
  active: boolean;
  onSelect: () => void;
  onRemove: () => void;
}) {
  const [confirming, setConfirming] = useState(false);
  return (
    <li className="group relative">
      <button
        type="button"
        onClick={onSelect}
        aria-current={active ? "page" : undefined}
        className={cn(
          "flex w-full items-start gap-2 rounded-[10px] px-2.5 py-2 text-left text-[0.8125rem] outline-none transition-colors hover:bg-accent/60 focus-visible:ring-[3px] focus-visible:ring-ring/40",
          active && "bg-accent text-accent-foreground",
        )}
      >
        {thread.busy ? (
          <Loader2 className="mt-0.5 size-3.5 shrink-0 animate-spin text-primary" strokeWidth={STROKE.medium} aria-hidden="true" />
        ) : (
          <MessageSquare className="mt-0.5 size-3.5 shrink-0 text-muted-foreground" strokeWidth={STROKE.regular} aria-hidden="true" />
        )}
        <span className="min-w-0 flex-1">
          <span className="line-clamp-2 leading-5 font-medium">{thread.title}</span>
          <span className="text-[0.6875rem] text-muted-foreground">
            {thread.busy ? "Answering…" : when(thread.updatedAt)}
          </span>
        </span>
      </button>
      {confirming ? (
        <div
          className="mt-1 mb-1.5 flex items-center gap-1.5 rounded-[10px] border border-border bg-card px-2.5 py-2 text-[0.6875rem] text-muted-foreground"
          role="group"
          aria-label="Confirm removing the conversation"
        >
          <span className="flex-1 leading-4">Remove from your list? A copy is kept for 30 days for quality review.</span>
          <Button size="sm" variant="destructive" className="h-6 px-2 text-[0.6875rem]" onClick={onRemove}>
            Remove
          </Button>
          <Button size="icon-sm" variant="ghost" className="size-6" onClick={() => setConfirming(false)} aria-label="Keep it">
            <X className="size-3.5" strokeWidth={STROKE.medium} aria-hidden="true" />
          </Button>
        </div>
      ) : (
        <button
          type="button"
          onClick={() => setConfirming(true)}
          className="absolute top-1.5 right-1.5 grid size-6 place-items-center rounded-md text-muted-foreground opacity-0 outline-none transition-opacity group-hover:opacity-100 hover:bg-background hover:text-destructive focus-visible:opacity-100 focus-visible:ring-[3px] focus-visible:ring-ring/40"
          aria-label={`Remove "${thread.title}" from your list`}
        >
          <Trash2 className="size-3.5" strokeWidth={STROKE.regular} aria-hidden="true" />
        </button>
      )}
    </li>
  );
}

/** The user's conversations, newest first. Several can be answering at once. */
export function ThreadSidebar({
  threads,
  activeKey,
  onSelect,
  onNew,
  onRemove,
  className,
}: {
  threads: Thread[];
  activeKey: string;
  onSelect: (key: string) => void;
  onNew: () => void;
  onRemove: (key: string) => void;
  className?: string;
}) {
  return (
    <nav className={cn("flex h-full flex-col gap-2 p-3", className)} aria-label="Conversations">
      <Button variant="outline" className="justify-start gap-2 rounded-[12px] bg-card" onClick={onNew}>
        <SquarePen className="size-4" strokeWidth={STROKE.medium} aria-hidden="true" />
        New conversation
      </Button>
      {threads.length > 0 ? (
        <ul className="-mx-1 flex-1 space-y-0.5 overflow-y-auto px-1 pb-4">
          {threads.map((t) => (
            <ThreadItem
              key={t.key}
              thread={t}
              active={t.key === activeKey}
              onSelect={() => onSelect(t.key)}
              onRemove={() => onRemove(t.key)}
            />
          ))}
        </ul>
      ) : (
        <p className="px-2 pt-2 text-xs leading-5 text-muted-foreground">
          Your conversations appear here. Each new question starts one; follow-ups stay in it.
        </p>
      )}
    </nav>
  );
}
