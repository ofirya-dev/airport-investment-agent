/** The first piece is short, so speech starts quickly; later pieces are longer, so fewer requests. */
const FIRST_CHUNK_CHARS = 220;
const CHUNK_CHARS = 600;
/** The server refuses longer text (MAX_SPEAK_CHARS); a longer sentence is cut at a word. */
const MAX_CHUNK_CHARS = 1000;

/** Markdown to plain text: tables, code and list markers dropped, whitespace collapsed. */
function toPlain(markdown: string): string {
  return markdown
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/^\s*\|.*$/gm, "")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/^\s*(?:[-+*]|\d+\.)\s+/gm, "")
    .replace(/[*_`]/g, "")
    .replace(/[#>|]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

/**
 * The whole answer as speech, in pieces of whole sentences (tables are left out: they are on
 * screen). The reader fetches one piece at a time and the next only as the current one nears its
 * end, so a listener who stops early pays only for what they heard. Splits after . ! ? and a
 * space, so decimals such as 81.7% stay whole.
 */
export function speechChunks(markdown: string): string[] {
  const plain = toPlain(markdown);
  if (!plain) return [];
  const chunks: string[] = [];
  let current = "";
  for (const sentence of plain.split(/(?<=[.!?])\s+/)) {
    const limit = chunks.length === 0 ? FIRST_CHUNK_CHARS : CHUNK_CHARS;
    if (current && current.length + sentence.length + 1 > limit) {
      chunks.push(current);
      current = sentence;
    } else {
      current = current ? `${current} ${sentence}` : sentence;
    }
  }
  if (current) chunks.push(current);
  return chunks.flatMap((chunk) =>
    chunk.length <= MAX_CHUNK_CHARS
      ? [chunk]
      : (chunk.match(new RegExp(`.{1,${MAX_CHUNK_CHARS - 100}}(?:\\s|$)`, "g")) ?? [chunk]).map((p) => p.trim()),
  );
}
