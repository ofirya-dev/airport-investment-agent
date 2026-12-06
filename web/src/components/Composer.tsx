import { ArrowUp, Square } from "lucide-react";
import { type ReactNode, useEffect, useRef } from "react";
import { IconSwap } from "@/components/IconSwap";
import { Button } from "@/components/ui/button";
import { STROKE } from "@/lib/utils";

const MAX_CHARS = 2000;

interface ComposerProps {
  value: string;
  onChange: (value: string) => void;
  onSend: () => void;
  onStop: () => void;
  busy: boolean;
  /** Extra controls left of the send button (the mic). */
  tools?: ReactNode;
}

/** Outer radius 22px with 6px padding, so the inner field uses 16px. */
export function Composer({ value, onChange, onSend, onStop, busy, tools }: ComposerProps) {
  const field = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    const el = field.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
  }, [value]);

  const canSend = value.trim().length > 0 && !busy;

  return (
    <form
      className="rounded-[22px] border border-border bg-card/85 p-1.5 shadow-[0_8px_30px_rgb(15_23_42/0.08)] backdrop-blur"
      onSubmit={(e) => {
        e.preventDefault();
        if (canSend) onSend();
      }}
    >
      <div className="flex items-end gap-1.5 rounded-[16px] bg-card px-1.5 py-1.5 ring-1 ring-border focus-within:ring-2 focus-within:ring-ring/45">
        <label htmlFor="chat-input" className="sr-only">
          Ask about US airports
        </label>
        <textarea
          id="chat-input"
          ref={field}
          rows={1}
          value={value}
          maxLength={MAX_CHARS}
          placeholder="Ask about US airports…"
          className="max-h-[200px] min-h-9 flex-1 resize-none bg-transparent px-2.5 py-2 text-[0.9375rem] leading-6 outline-none placeholder:text-muted-foreground"
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              if (canSend) onSend();
            }
          }}
          aria-describedby="chat-hint"
        />
        {tools}
        <Button
          type={busy ? "button" : "submit"}
          size="icon"
          className="rounded-[10px]"
          disabled={!busy && !canSend}
          onClick={busy ? onStop : undefined}
          aria-label={busy ? "Stop answering" : "Send message"}
        >
          <IconSwap
            on={busy}
            onIcon={<Square className="size-3.5 fill-current" strokeWidth={STROKE.semibold} />}
            offIcon={<ArrowUp className="size-[18px]" strokeWidth={STROKE.semibold} />}
          />
        </Button>
      </div>
      <p id="chat-hint" className="px-3 pt-1.5 pb-0.5 text-[0.6875rem] text-muted-foreground">
        Enter to send, Shift+Enter for a new line. Analysis support, not investment advice.
      </p>
    </form>
  );
}
