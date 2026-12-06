import { useEffect, useReducer, useRef } from "react";

/** Pauses after each piece of text, escalating like speech: a word, a clause, a sentence, a paragraph. */
export const PAUSE_MS = { word: 36, clause: 150, sentence: 290, paragraph: 500, tableRow: 80 } as const;

/** Where the next piece of `text` ends after `from`, and how long to pause after it. */
export function nextPiece(text: string, from: number): { end: number; pause: number } {
  // A table row shows whole: half a row of markdown pipes reads as noise.
  const lineStart = text.lastIndexOf("\n", from - 1) + 1;
  if (text.startsWith("|", lineStart) || (from === lineStart && text[from] === "|")) {
    const lineEnd = text.indexOf("\n", from);
    return { end: lineEnd === -1 ? text.length : lineEnd + 1, pause: PAUSE_MS.tableRow };
  }
  // One word with its trailing punctuation, then the whitespace after it.
  let end = from;
  while (end < text.length && /\s/.test(text[end]!)) end++;
  while (end < text.length && !/\s/.test(text[end]!)) end++;
  // Inside an open **bold** or `code` span, show up to its close at once, so the markers never show.
  for (const marker of ["**", "`"]) {
    if ((text.slice(0, end).split(marker).length - 1) % 2 === 1) {
      const close = text.indexOf(marker, end);
      if (close !== -1) {
        end = close + marker.length;
        while (end < text.length && !/\s/.test(text[end]!)) end++;
      }
    }
  }
  const wordEnd = end;
  while (end < text.length && /[ \t]/.test(text[end]!)) end++;
  if (text.startsWith("\n\n", end) || (text[end] === "\n" && text[end + 1] === undefined)) {
    while (end < text.length && text[end] === "\n") end++;
    return { end, pause: PAUSE_MS.paragraph };
  }
  if (text[end] === "\n") {
    end++;
    return { end, pause: PAUSE_MS.sentence };
  }
  const last = text[wordEnd - 1] ?? "";
  const trimmed = last === "*" || last === ")" || last === '"' ? text.slice(0, wordEnd).replace(/[*)"]+$/, "").at(-1) ?? "" : last;
  if (/[.!?]/.test(trimmed)) return { end, pause: PAUSE_MS.sentence };
  if (/[,;:—]/.test(trimmed)) return { end, pause: PAUSE_MS.clause };
  return { end, pause: PAUSE_MS.word };
}

const reducedMotion = () =>
  typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

/**
 * Prints text the way a person speaks it: word by word, with longer pauses at commas, sentence
 * ends and paragraph breaks. One timer loop runs while there is text to show; new text from the
 * stream joins the queue without resetting the pauses. Text already there when the view mounts (a
 * reopened thread) shows at once; `hold` keeps it from starting (while the work steps are still
 * being shown); `skip` shows the rest at once (the reader asked to stop the printing). Long answers
 * speed up a little, so the reader is never kept far behind the model.
 */
export function useTypewriter(text: string, hold = false, skip = false): { shown: string; done: boolean } {
  const shown = useRef(text.length);
  const latest = useRef(text);
  latest.current = text;
  const timer = useRef<number | null>(null);
  const [, rerender] = useReducer((n: number) => n + 1, 0);

  useEffect(() => {
    if (skip) {
      if (timer.current !== null) window.clearTimeout(timer.current);
      timer.current = null;
      if (shown.current < text.length) {
        shown.current = text.length;
        rerender();
      }
      return;
    }
    if (hold || timer.current !== null || shown.current >= text.length) return;
    if (reducedMotion()) {
      shown.current = text.length;
      rerender();
      return;
    }
    const step = () => {
      const full = latest.current;
      if (shown.current >= full.length) {
        timer.current = null; // idle until more text arrives
        return;
      }
      const { end, pause } = nextPiece(full, shown.current);
      shown.current = Math.max(end, shown.current + 1);
      rerender();
      const backlog = full.length - shown.current;
      const speed = backlog > 2500 ? 0.6 : backlog > 1200 ? 0.8 : 1;
      timer.current = window.setTimeout(step, pause * speed);
    };
    timer.current = window.setTimeout(step, 0);
  }, [text, hold, skip]);

  useEffect(
    () => () => {
      if (timer.current !== null) window.clearTimeout(timer.current);
      timer.current = null; // so a remount (React's dev double-mount too) starts the loop again
    },
    [],
  );

  const length = Math.min(shown.current, text.length);
  return { shown: text.slice(0, length), done: length >= text.length };
}

/**
 * How many of `total` items to show, adding one at a time no faster than every `minMs`, so each
 * step of the work stays on screen long enough to read. Items there at mount show at once, and
 * `skip` shows them all.
 */
export function usePaced(total: number, minMs: number, skip = false): number {
  const visible = useRef(total);
  const lastAt = useRef(performance.now()); // the steps there at mount get their full time too
  const [, rerender] = useReducer((n: number) => n + 1, 0);
  if (skip) visible.current = Math.max(visible.current, total);
  useEffect(() => {
    if (visible.current >= total) return;
    const wait = Math.max(0, minMs - (performance.now() - lastAt.current));
    const t = window.setTimeout(() => {
      visible.current += 1;
      lastAt.current = performance.now();
      rerender();
    }, wait);
    return () => window.clearTimeout(t);
  });
  return Math.min(visible.current, total);
}
