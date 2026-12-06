import { type RefObject, useEffect, useLayoutEffect, useState } from "react";

interface Box {
  left: number;
  top: number;
  width: number;
  height: number;
}

interface Layer {
  key: number;
  boxes: Box[];
  leaving: boolean;
}

const FADE_MS = 350;

const isWordChar = (ch: string) => /[\p{L}\p{N}]/u.test(ch);

/** The letters and digits under `root`, lower-cased, and the text node and offset of each. Matching
 * on these alone ignores the spacing and punctuation that markdown rendering changes. */
function indexText(root: HTMLElement) {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const map: { node: Text; offset: number }[] = [];
  let text = "";
  for (let node = walker.nextNode() as Text | null; node; node = walker.nextNode() as Text | null) {
    for (let i = 0; i < node.data.length; i++) {
      const ch = node.data.charAt(i); // UTF-16 offsets, as Range expects
      if (!isWordChar(ch)) continue;
      text += ch.toLowerCase();
      map.push({ node, offset: i });
    }
  }
  return { text, map };
}

const skeleton = (s: string) => Array.from(s).filter(isWordChar).join("").toLowerCase();

/** Rectangles, relative to `root`, of the rendered text that matches `sentence`. */
function boxesFor(root: HTMLElement, sentence: string): Box[] {
  const { text, map } = indexText(root);
  const needle = skeleton(sentence);
  const start = needle ? text.indexOf(needle) : -1;
  if (start < 0) return [];
  const from = map[start];
  const to = map[start + needle.length - 1];
  if (!from || !to) return [];
  const range = document.createRange();
  range.setStart(from.node, from.offset);
  range.setEnd(to.node, to.offset + 1);
  // Take in a closing full stop or bracket right after the last letter, so the tint ends cleanly.
  const after = to.node.data.slice(to.offset + 1).match(/^[^\s\p{L}\p{N}]*/u)?.[0].length ?? 0;
  if (after) range.setEnd(to.node, to.offset + 1 + after);
  const origin = root.getBoundingClientRect();
  return Array.from(range.getClientRects())
    .filter((r) => r.width > 1)
    .map((r) => ({
      left: r.left - origin.left - 3,
      top: r.top - origin.top - 1,
      width: r.width + 6,
      height: r.height + 2,
    }));
}

/**
 * Tints the sentence being read aloud with a soft gradient behind the text. Draws positioned
 * boxes from the text's own line rectangles instead of wrapping words in new elements, so the
 * rendered markdown is never touched. The old sentence fades out as the new one fades in.
 */
export function SpeechHighlight({ target, sentence }: { target: RefObject<HTMLElement | null>; sentence: string | null }) {
  const [layers, setLayers] = useState<Layer[]>([]);
  const [tick, setTick] = useState(0);

  // Re-measure when the text reflows (window resize, cards loading below).
  useEffect(() => {
    const root = target.current;
    if (!root) return;
    const observer = new ResizeObserver(() => setTick((t) => t + 1));
    observer.observe(root);
    return () => observer.disconnect();
  }, [target]);

  useLayoutEffect(() => {
    const root = target.current;
    const boxes = root && sentence ? boxesFor(root, sentence) : [];
    setLayers((current) => {
      const live = current.find((l) => !l.leaving);
      // Same sentence after a reflow: move the boxes, no fade.
      if (live && sentence && live.key === sentenceKey(sentence))
        return current.map((l) => (l === live ? { ...l, boxes } : l));
      const leaving = current.map((l) => ({ ...l, leaving: true }));
      return boxes.length ? [...leaving, { key: sentenceKey(sentence), boxes, leaving: false }] : leaving;
    });
  }, [sentence, target, tick]);

  // Drop layers once they have faded out.
  useEffect(() => {
    if (!layers.some((l) => l.leaving)) return;
    const timer = window.setTimeout(() => setLayers((all) => all.filter((l) => !l.leaving)), FADE_MS);
    return () => window.clearTimeout(timer);
  }, [layers]);

  return (
    <div className="pointer-events-none absolute inset-0 -z-10" aria-hidden="true">
      {layers.map((layer) =>
        layer.boxes.map((box, i) => (
          <span
            key={`${layer.key}-${i}`}
            className="speech-tint"
            data-leaving={layer.leaving}
            style={{ left: box.left, top: box.top, width: box.width, height: box.height }}
          />
        )),
      )}
    </div>
  );
}

function sentenceKey(sentence: string | null): number {
  let hash = 0;
  for (const ch of sentence ?? "") hash = (hash * 31 + ch.charCodeAt(0)) | 0;
  return hash;
}
