/** About 40 seconds of speech: the gist of the answer. The cards and the text carry the detail. */
export const MAX_SPOKEN_CHARS = 600;

/** Markdown to plain text: tables, code and list markers dropped, whitespace collapsed. */
function toPlain(markdown: string): string {
  return markdown
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/^\s*\|.*$/gm, "")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/[*_`]/g, "")
    .replace(/[#>|]/g, " ")
    .replace(/^\s*(?:[-+]|\d+\.)\s+/gm, "")
    .replace(/\s+/g, " ")
    .trim();
}

/**
 * The sentences read aloud for an answer: whole sentences up to MAX_SPOKEN_CHARS, so the voice
 * reads the conclusion rather than every number. Splits after . ! ? and a space, so decimals such
 * as 81.7% stay whole.
 */
export function spokenSentences(markdown: string): string[] {
  const plain = toPlain(markdown);
  if (!plain) return [];
  const out: string[] = [];
  let length = 0;
  for (const sentence of plain.split(/(?<=[.!?])\s+/)) {
    if (length + sentence.length > MAX_SPOKEN_CHARS) break;
    out.push(sentence);
    length += sentence.length + 1;
  }
  return out.length ? out : [plain.slice(0, MAX_SPOKEN_CHARS)];
}

/** Which sentence is being heard after `fraction` (0-1) of the audio, assuming speech time is
 * proportional to characters. Good enough to follow along sentence by sentence. */
export function sentenceAt(sentences: string[], fraction: number): number {
  const total = sentences.reduce((sum, s) => sum + s.length, 0);
  let seen = 0;
  for (const [i, sentence] of sentences.entries()) {
    seen += sentence.length;
    if (fraction * total < seen) return i;
  }
  return sentences.length - 1;
}
