import { useEffect, useRef } from "react";
import { type LevelVerdict, measure, verdict } from "@/lib/level";
import { cn } from "@/lib/utils";

const BARS = 28;
const BAR_EVERY_MS = 60; // a new bar this often: the strip shows the last ~1.7 s
const FLOOR_DB = -60;

const BAR_CLASS: Record<LevelVerdict, string> = {
  silent: "bg-muted-foreground/30",
  quiet: "bg-warning",
  good: "bg-success",
  loud: "bg-destructive",
};

/**
 * The microphone level while recording, as a scrolling strip of bars: their height follows the
 * voice and their colour says whether it is too quiet, good or too loud. Drawn straight to the
 * DOM on each animation frame, so the app does not re-render 60 times a second.
 */
export function LevelMeter({ analyser }: { analyser: AnalyserNode }) {
  const bars = useRef<(HTMLSpanElement | null)[]>([]);

  useEffect(() => {
    const samples = new Float32Array(analyser.fftSize);
    const history: { height: number; verdict: LevelVerdict }[] = [];
    let frame = 0;
    let lastBar = 0;
    const draw = (now: number) => {
      if (now - lastBar >= BAR_EVERY_MS) {
        lastBar = now;
        analyser.getFloatTimeDomainData(samples);
        const level = measure(samples);
        history.push({
          height: Math.min(1, Math.max(0.06, (level.db - FLOOR_DB) / -FLOOR_DB)),
          verdict: verdict(level),
        });
        if (history.length > BARS) history.shift();
        history.forEach((bar, i) => {
          const el = bars.current[BARS - history.length + i];
          if (!el) return;
          el.style.transform = `scaleY(${bar.height})`;
          el.className = cn("level-bar", BAR_CLASS[bar.verdict]);
        });
      }
      frame = requestAnimationFrame(draw);
    };
    frame = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(frame);
  }, [analyser]);

  return (
    <span className="flex h-4 items-center gap-[2px]" aria-hidden="true">
      {Array.from({ length: BARS }, (_, i) => (
        <span key={i} ref={(el) => void (bars.current[i] = el)} className="level-bar bg-muted-foreground/30" />
      ))}
    </span>
  );
}
