/** Signal level of one block of microphone samples, as a recording engineer reads it. */
export interface Level {
  /** RMS level in dB relative to full scale: 0 is the loudest possible, -60 is near silence. */
  db: number;
  /** The block reached full scale, so the sound is being cut off. */
  clipping: boolean;
}

export type LevelVerdict = "silent" | "quiet" | "good" | "loud";

/** Speech at a normal distance sits around -30 to -12 dBFS RMS on most laptop and phone mics. */
export const QUIET_BELOW_DB = -45;
export const SILENT_BELOW_DB = -55;
export const LOUD_ABOVE_DB = -6;

export function measure(samples: Float32Array): Level {
  let sum = 0;
  let peak = 0;
  for (const v of samples) {
    sum += v * v;
    peak = Math.max(peak, Math.abs(v));
  }
  const rms = Math.sqrt(sum / Math.max(samples.length, 1));
  return { db: rms > 0 ? Math.max(20 * Math.log10(rms), -90) : -90, clipping: peak >= 0.99 };
}

export function verdict({ db, clipping }: Level): LevelVerdict {
  if (clipping || db > LOUD_ABOVE_DB) return "loud";
  if (db < SILENT_BELOW_DB) return "silent";
  if (db < QUIET_BELOW_DB) return "quiet";
  return "good";
}

export const VERDICT_TEXT: Record<LevelVerdict, string> = {
  silent: "Can't hear you",
  quiet: "Quiet: move closer",
  good: "Good level",
  loud: "Too loud: move back",
};
