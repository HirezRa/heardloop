/**
 * Pre-publish checklist (#80): warnings only, never blocking. Rules only (no AI).
 * Foreign-script detection mirrors heardloop.ai_assist.find_foreign_words for post text.
 */

/** LinkedIn feed preview fold (same as the editor preview). */
export const SEE_MORE_AT = 210;

/** Same rule as unicodeFormat.hashtags (kept local so Node strip-types tests need no Vite resolve). */
function hashtagsIn(text: string): string[] {
  const found = new Map<string, string>();
  for (const m of text.matchAll(/(?<![\p{L}\p{N}_#])#([\p{L}\p{N}][\p{L}\p{N}\p{M}_]*)/gu)) {
    const key = m[1].toLowerCase();
    if (!found.has(key)) found.set(key, m[1]);
  }
  return [...found.values()];
}

export type PrePublishWarning =
  | { code: 'hook_see_more' }
  | { code: 'hashtags_few'; count: number }
  | { code: 'hashtags_many'; count: number }
  | { code: 'link_in_body' }
  | { code: 'never_say'; words: string[] }
  | { code: 'mixed_direction'; lines: number }
  | { code: 'unknown_number'; numbers: string[] }
  | { code: 'foreign_script'; words: string[] };

export type PrePublishOptions = {
  /** Owner "never say" list (voice profile). Empty = skip. */
  neverSay?: string[];
  /** Numbers / figures allowed by the story bank. Empty = skip. */
  storyBankNumbers?: string[];
};

const URL_IN_BODY = /(?:https?:\/\/|www\.)[^\s]+/i;
const BIDI_MARK = /[\u200E\u200F\u202A-\u202E\u2066-\u2069]/;
const HEBREW = /[\u0590-\u05FF]/;
const ARABIC = /[\u0600-\u06FF]/;
const CYRILLIC = /[\u0400-\u04FF]/;
const CJK = /[\u3040-\u30FF\u3400-\u9FFF\uAC00-\uD7AF]/;
const LATIN_DIACRITIC = /[A-Za-z\u00C0-\u024F]*[\u00C0-\u024F][A-Za-z\u00C0-\u024F]*/;
const WORD = /[\p{L}\p{N}_]+(?:['’\-][\p{L}\p{N}_]+)*/gu;
const NUMBER_TOKEN = /(?<![\p{L}\p{N}_])(\d+(?:[.,]\d+)?)(?![\p{L}\p{N}_])/gu;

type Script =
  | 'hebrew'
  | 'arabic'
  | 'cyrillic'
  | 'cjk'
  | 'latin_diacritic'
  | 'latin_ascii';

function scriptsIn(text: string): Set<Script> {
  const found = new Set<Script>();
  if (HEBREW.test(text)) found.add('hebrew');
  if (ARABIC.test(text)) found.add('arabic');
  if (CYRILLIC.test(text)) found.add('cyrillic');
  if (CJK.test(text)) found.add('cjk');
  if (/[\u00C0-\u024F]/.test(text)) found.add('latin_diacritic');
  if (/[A-Za-z]/.test(text)) found.add('latin_ascii');
  return found;
}

function wordForbidden(word: string, allowed: Set<Script>): boolean {
  const scripts = scriptsIn(word);
  if ([...scripts].every((s) => s === 'latin_ascii') && scripts.size <= 1) return false;
  if (scripts.size === 0) return false;
  for (const s of scripts) {
    if (!allowed.has(s)) return true;
  }
  return false;
}

function foreignPieces(word: string, allowed: Set<Script>): string[] {
  if (!wordForbidden(word, allowed)) return [];
  const pieces: string[] = [];
  if (!allowed.has('latin_diacritic')) {
    for (const m of word.matchAll(new RegExp(LATIN_DIACRITIC.source, 'g'))) pieces.push(m[0]);
  }
  if (!allowed.has('arabic')) {
    for (const m of word.matchAll(/[\u0600-\u06FF]+/g)) pieces.push(m[0]);
  }
  if (!allowed.has('cyrillic')) {
    for (const m of word.matchAll(/[\u0400-\u04FF]+/g)) pieces.push(m[0]);
  }
  if (!allowed.has('cjk')) {
    for (const m of word.matchAll(/[\u3040-\u30FF\u3400-\u9FFF\uAC00-\uD7AF]+/g)) pieces.push(m[0]);
  }
  if (!allowed.has('hebrew')) {
    for (const m of word.matchAll(/[\u0590-\u05FF]+/g)) pieces.push(m[0]);
  }
  return pieces.length ? pieces : [word];
}

/**
 * Words (or foreign runs) that use scripts outside the post's base (Hebrew and/or Latin).
 * Plain ASCII brands stay allowed. Arabic / Cyrillic / CJK / unexpected diacritics are flagged.
 */
export function findForeignWordsInPost(text: string): string[] {
  const present = scriptsIn(text);
  const allowed = new Set<Script>(['latin_ascii']);
  if (present.has('hebrew')) allowed.add('hebrew');
  // Latin-only (or Latin-majority without Hebrew): diacritics are expected.
  if (!present.has('hebrew')) allowed.add('latin_diacritic');
  const seen = new Set<string>();
  const out: string[] = [];
  for (const match of text.matchAll(WORD)) {
    for (const piece of foreignPieces(match[0], allowed)) {
      const key = piece.toLocaleLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      out.push(piece);
      if (out.length >= 12) return out;
    }
  }
  return out;
}

/** Lines with both Hebrew and Latin letters and no explicit bidi mark. */
export function mixedDirectionLineCount(text: string): number {
  let n = 0;
  for (const line of text.split('\n')) {
    if (!line.trim()) continue;
    if (BIDI_MARK.test(line)) continue;
    const hasHe = HEBREW.test(line);
    const hasLat = /[A-Za-z]/.test(line);
    if (hasHe && hasLat) n += 1;
  }
  return n;
}

function hookCutsAwkwardly(body: string): boolean {
  const chars = Array.from(body);
  if (chars.length <= SEE_MORE_AT) return false;
  const preview = chars.slice(0, SEE_MORE_AT).join('');
  // A break or sentence end in the fold means the hook can land before "see more".
  // Ellipsis / sof pasuq / ideographic full stop via escapes (English-only repo).
  return !/[\n.!?\u2026\u05c3\u3002]/.test(preview);
}

function neverSayHits(body: string, list: string[]): string[] {
  const hits: string[] = [];
  const seen = new Set<string>();
  for (const raw of list) {
    const word = raw.trim();
    if (!word) continue;
    const key = word.toLocaleLowerCase();
    if (seen.has(key)) continue;
    const escaped = key.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    // Latin: whole-word. Hebrew / mixed phrases: case-insensitive substring.
    const re = /[A-Za-z]/.test(key)
      ? new RegExp(`(?:^|[^\\p{L}\\p{N}_])${escaped}(?![\\p{L}\\p{N}_])`, 'iu')
      : new RegExp(escaped, 'iu');
    if (!re.test(body)) continue;
    seen.add(key);
    hits.push(word);
    if (hits.length >= 8) break;
  }
  return hits;
}

function unknownNumbers(body: string, bank: string[]): string[] {
  const allowed = new Set(bank.map((n) => n.replace(/\s/g, '').toLocaleLowerCase()).filter(Boolean));
  if (allowed.size === 0) return [];
  const found: string[] = [];
  const seen = new Set<string>();
  for (const m of body.matchAll(NUMBER_TOKEN)) {
    const raw = m[1];
    const key = raw.replace(/\s/g, '').toLocaleLowerCase();
    if (allowed.has(key) || seen.has(key)) continue;
    seen.add(key);
    found.push(raw);
    if (found.length >= 8) break;
  }
  return found;
}

/** Run all pre-publish rules. Empty / whitespace body → no warnings. */
export function prePublishWarnings(body: string, options: PrePublishOptions = {}): PrePublishWarning[] {
  const text = body.replace(/\r\n/g, '\n').replace(/\r/g, '\n');
  if (!text.trim()) return [];

  const out: PrePublishWarning[] = [];

  if (hookCutsAwkwardly(text)) out.push({ code: 'hook_see_more' });

  const tags = hashtagsIn(text);
  if (tags.length < 3) out.push({ code: 'hashtags_few', count: tags.length });
  else if (tags.length > 5) out.push({ code: 'hashtags_many', count: tags.length });

  if (URL_IN_BODY.test(text)) out.push({ code: 'link_in_body' });

  const never = neverSayHits(text, options.neverSay ?? []);
  if (never.length) out.push({ code: 'never_say', words: never });

  const mixed = mixedDirectionLineCount(text);
  if (mixed > 0) out.push({ code: 'mixed_direction', lines: mixed });

  const nums = unknownNumbers(text, options.storyBankNumbers ?? []);
  if (nums.length) out.push({ code: 'unknown_number', numbers: nums });

  const foreign = findForeignWordsInPost(text);
  if (foreign.length) out.push({ code: 'foreign_script', words: foreign });

  return out;
}
