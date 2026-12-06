import { Loader2, Mic, Square, Volume2, VolumeX } from "lucide-react";
import { IconSwap } from "@/components/IconSwap";
import { Button } from "@/components/ui/button";
import type { MicState } from "@/hooks/useVoice";
import { STROKE, cn } from "@/lib/utils";

export function MicButton({ state, onToggle, disabled }: { state: MicState; onToggle: () => void; disabled?: boolean }) {
  const recording = state === "recording";
  const label = recording ? "Stop recording and send" : state === "transcribing" ? "Transcribing" : "Ask by voice";
  return (
    <Button
      type="button"
      variant="ghost"
      size="icon"
      className={cn("rounded-[10px]", recording && "bg-destructive/10 text-destructive hover:bg-destructive/15")}
      onClick={onToggle}
      disabled={disabled || state === "transcribing"}
      aria-label={label}
      aria-pressed={recording}
      title={label}
    >
      {state === "transcribing" ? (
        <Loader2 className="size-[18px] animate-spin" strokeWidth={STROKE.regular} aria-hidden="true" />
      ) : (
        <IconSwap
          on={recording}
          onIcon={<Square className="size-3.5 fill-current" strokeWidth={STROKE.semibold} />}
          offIcon={<Mic className="size-[18px]" strokeWidth={STROKE.regular} />}
        />
      )}
    </Button>
  );
}

export function SpeakerToggle({ on, onToggle }: { on: boolean; onToggle: () => void }) {
  return (
    <Button
      variant="ghost"
      size="icon-sm"
      onClick={onToggle}
      aria-pressed={on}
      aria-label={on ? "Stop reading answers aloud" : "Read answers aloud"}
      title={on ? "Reading answers aloud" : "Read answers aloud"}
      className={cn(on && "bg-accent text-accent-foreground hover:bg-accent")}
    >
      <IconSwap
        on={on}
        onIcon={<Volume2 className="size-4" strokeWidth={STROKE.medium} />}
        offIcon={<VolumeX className="size-4" strokeWidth={STROKE.medium} />}
      />
    </Button>
  );
}
