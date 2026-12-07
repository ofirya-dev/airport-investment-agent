import { useEffect, useRef, useState } from "react";
import { type LevelVerdict, VERDICT_TEXT, measure, verdict } from "@/lib/level";
import { cn } from "@/lib/utils";

const BARS = 28;
const BAR_EVERY_MS = 60; // a new bar this often: the strip shows the last ~1.7 s
const TEXT_EVERY_MS = 250; // the dB figure changes this often, so it can be read
const FLOOR_DB = -60;

const BAR_CLASS: Record<LevelVerdict, string> = {
  silent: "bg-muted-foreground/30",
  quiet: "bg-warning",
  good: "bg-success",
  loud: "bg-destructive",
};

/**
 * The microphone level while recording: a scrolling strip of bars, the level in dB, and whether it
 * is good for transcription. Bars and figure are drawn straight to the DOM on each animation frame,
 * so the app does not re-render 60 times a second; only a change of verdict re-renders this.
 */
export function LevelMeter({ analyser }: { analyser: AnalyserNode }) {
  const bars = useRef<(HTMLSpanElement | null)[]>([]);
  const figure = useRef<HTMLSpanElement>(null);
  const [state, setState] = useState<LevelVerdict>("silent");

  useEffect(() => {
    const samples = new Float32Array(analyser.fftSize);
    const history: { height: number; verdict: LevelVerdict }[] = [];
    let frame = 0;
    let lastBar = 0;
    let lastText = 0;
    let peakDb = FLOOR_DB;
    let current: LevelVerdict = "silent";
    const draw = (now: number) => {
      analyser.getFloatTimeDomainData(samples);
      const level = measure(samples);
      peakDb = Math.max(peakDb, level.db);
      if (now - lastBar >= BAR_EVERY_MS) {
        lastBar = now;
        const v = verdict(level);
        history.push({ height: Math.min(1, Math.max(0.06, (level.db - FLOOR_DB) / -FLOOR_DB)), verdict: v });
        if (history.length > BARS) history.shift();
        history.forEach((bar, i) => {
          const el = bars.current[BARS - history.length + i];
          if (!el) return;
          el.style.transform = `scaleY(${bar.height})`;
          el.className = cn("level-bar", BAR_CLASS[bar.verdict]);
        });
        if (v !== current) {
          current = v;
          setState(v);
        }
      }
      if (now - lastText >= TEXT_EVERY_MS && figure.current) {
        lastText = now;
        figure.current.textContent = `${Math.round(Math.max(peakDb, FLOOR_DB))} dB`;
        peakDb = FLOOR_DB;
      }
      frame = requestAnimationFrame(draw);
    };
    frame = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(frame);
  }, [analyser]);

  return (
    <span className="inline-flex items-center gap-2">
      <span className="flex h-4 items-center gap-[2px]" aria-hidden="true">
        {Array.from({ length: BARS }, (_, i) => (
          <span key={i} ref={(el) => void (bars.current[i] = el)} className="level-bar bg-muted-foreground/30" />
        ))}
      </span>
      <span ref={figure} className="w-12 text-right font-mono text-[0.6875rem] tabular-nums" aria-hidden="true">
        -60 dB
      </span>
      <span
        className={cn(
          "font-medium",
          state === "good" && "text-success",
          state === "quiet" && "text-warning-foreground",
          state === "loud" && "text-destructive",
        )}
        aria-live="polite"
      >
        {VERDICT_TEXT[state]}
      </span>
    </span>
  );
}
