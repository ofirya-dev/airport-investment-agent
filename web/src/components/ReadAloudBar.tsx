import { Loader2, Pause, Play, RotateCcw, Square } from "lucide-react";
import { IconSwap } from "@/components/IconSwap";
import { Button } from "@/components/ui/button";
import { type Reader, SPEECH_RATES } from "@/hooks/useVoice";
import { STROKE, cn } from "@/lib/utils";

/**
 * Listen controls under an answer: play or pause, restart, stop and 1x / 1.5x speed. Restart and
 * stop appear only while this answer is being read, so an idle answer shows one small button.
 */
export function ReadAloudBar({
  reader,
  messageId,
  text,
  blocked,
}: {
  reader: Reader;
  messageId: string;
  text: string;
  /** Why listening is unavailable right now (the microphone is in use), or undefined. */
  blocked?: string;
}) {
  const { state, rate } = reader;
  const mine = state.messageId === messageId;
  const status = mine ? state.status : "idle";
  const playing = status === "playing";
  const active = status !== "idle";
  const label = playing ? "Pause" : status === "paused" ? "Resume" : "Listen";

  return (
    <div
      className={cn(
        "inline-flex items-center gap-0.5 rounded-full border border-border bg-card/80 p-0.5 text-xs text-muted-foreground shadow-xs",
        active && "border-ring/30 text-foreground",
      )}
      role="group"
      aria-label="Read this answer aloud"
    >
      <Button
        variant="ghost"
        size="sm"
        className="h-7 gap-1.5 rounded-full px-2.5 text-xs"
        onClick={() => reader.toggle(messageId, text)}
        disabled={status === "loading" || (blocked !== undefined && !active)}
        title={blocked && !active ? blocked : undefined}
        aria-label={blocked && !active ? `${label} this answer (${blocked.toLowerCase()})` : `${label} this answer`}
      >
        {status === "loading" ? (
          <Loader2 className="size-3.5 animate-spin" strokeWidth={STROKE.medium} aria-hidden="true" />
        ) : (
          <IconSwap
            on={playing}
            onIcon={<Pause className="size-3.5 fill-current" strokeWidth={STROKE.medium} />}
            offIcon={<Play className="size-3.5 fill-current" strokeWidth={STROKE.medium} />}
          />
        )}
        {status === "loading" ? "Loading" : label}
      </Button>
      {active && (
        <>
          <Button
            variant="ghost"
            size="icon-sm"
            className="size-7 rounded-full"
            onClick={reader.restart}
            disabled={status === "loading"}
            aria-label="Restart from the beginning"
            title="Restart"
          >
            <RotateCcw className="size-3.5" strokeWidth={STROKE.medium} aria-hidden="true" />
          </Button>
          <Button
            variant="ghost"
            size="icon-sm"
            className="size-7 rounded-full"
            onClick={reader.stop}
            aria-label="Stop reading (Esc)"
            title="Stop (Esc)"
          >
            <Square className="size-3 fill-current" strokeWidth={STROKE.medium} aria-hidden="true" />
          </Button>
        </>
      )}
      <span className="mx-0.5 h-4 w-px bg-border" aria-hidden="true" />
      <div className="flex items-center" role="radiogroup" aria-label="Reading speed">
        {SPEECH_RATES.map((r) => (
          <button
            key={r}
            type="button"
            role="radio"
            aria-checked={rate === r}
            onClick={() => reader.setRate(r)}
            className={cn(
              "h-7 rounded-full px-2 font-medium tabular-nums transition-colors outline-none hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring/40",
              rate === r && "bg-accent text-accent-foreground",
            )}
          >
            {r}×
          </button>
        ))}
      </div>
    </div>
  );
}
