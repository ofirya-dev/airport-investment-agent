import { Loader2, Mic, Square, Volume2, VolumeX } from "lucide-react";
import { IconSwap } from "@/components/IconSwap";
import { Button } from "@/components/ui/button";
import type { MicState } from "@/hooks/useVoice";
import { STROKE, cn } from "@/lib/utils";

export function MicButton({ state, onToggle, disabled }: { state: MicState; onToggle: () => void; disabled?: boolean }) {
  const recording = state === "recording";
  const busy = state === "starting" || state === "transcribing";
  const label = recording
    ? "Stop recording"
    : state === "starting"
      ? "Starting the microphone"
      : state === "transcribing"
        ? "Transcribing"
        : "Ask by voice";
  return (
    <Button
      type="button"
      variant="ghost"
      size="icon"
      className={cn("rounded-[10px]", recording && "bg-destructive/10 text-destructive hover:bg-destructive/15")}
      onClick={onToggle}
      disabled={disabled || busy}
      aria-label={label}
      aria-pressed={recording}
      title={label}
    >
      {busy ? (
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

/** Auto-read of new answers, off by default. While an answer is being read it becomes a stop
 * button (Escape also stops). Each answer also has its own listen controls. */
export function SpeakerToggle({
  on,
  speaking,
  onToggle,
  onStop,
}: {
  on: boolean;
  speaking: boolean;
  onToggle: () => void;
  onStop: () => void;
}) {
  const label = speaking ? "Stop reading (Esc)" : on ? "Turn off reading new answers aloud" : "Read new answers aloud";
  return (
    <Button
      variant="ghost"
      size="icon-sm"
      onClick={speaking ? onStop : onToggle}
      aria-pressed={on}
      aria-label={label}
      title={label}
      className={cn(on && "bg-accent text-accent-foreground hover:bg-accent")}
    >
      {speaking ? (
        <Square className="size-3 fill-current" strokeWidth={STROKE.semibold} aria-hidden="true" />
      ) : (
        <IconSwap
          on={on}
          onIcon={<Volume2 className="size-4" strokeWidth={STROKE.medium} />}
          offIcon={<VolumeX className="size-4" strokeWidth={STROKE.medium} />}
        />
      )}
    </Button>
  );
}
