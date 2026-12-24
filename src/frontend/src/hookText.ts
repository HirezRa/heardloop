/** Hook library helpers (#85). Kept free of React and i18n so Node strip-types tests can import them. */

const SENTENCE_END = /[\n.!?\u2026\u05c3\u3002]/;
const MORE_END = /[.!?\u2026\u05c3\u3002]/;

/**
 * Put `opening` in place of the post's first sentence or line. A short post is not replaced as a whole:
 * only its first sentence goes. Without any sentence end the opening is added above the text.
 */
export function replaceOpening(body: string, opening: string): string {
  const next = opening.trim();
  const text = body.replace(/\r\n?/g, '\n').replace(/^\s+/, '');
  if (!text) return next;
  if (!next) return body;
  const m = SENTENCE_END.exec(text);
  if (!m) return `${next}\n\n${text}`;
  let end = m[0] === '\n' ? m.index : m.index + 1;
  if (m[0] !== '\n') while (end < text.length && MORE_END.test(text[end])) end++;
  const rest = text.slice(end);
  if (!rest.trim()) return next;
  return next + (/^\s/.test(rest) ? rest : ` ${rest}`);
}

/** "8.0%" style engagement rate, or null when the post has no impressions yet. */
export function ratePercent(rate: number | null | undefined): string | null {
  if (rate === null || rate === undefined || !Number.isFinite(rate)) return null;
  return `${(rate * 100).toFixed(1)}%`;
}
