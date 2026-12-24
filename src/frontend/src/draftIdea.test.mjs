/**
 * Ask before write helpers (#83).
 * Run: node --experimental-strip-types ./src/draftIdea.test.mjs
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { STORY_ITEM_MAX, answersToSend, storyItem } from './draftIdea.ts';

const q = (question, answer, skipped = false) => ({ question, answer, skipped, saved: false });

assert.deepEqual(
  answersToSend([q('What was the result?', ' 40 signups '), q('When?', '   '), q('Who?', 'Dana', true)]),
  [{ question: 'What was the result?', answer: '40 signups' }],
);
assert.deepEqual(answersToSend([]), []);

const hebrew = '\u05db\u05de\u05d4 \u05dc\u05e7\u05d5\u05d7\u05d5\u05ea?';
assert.equal(storyItem(q(` ${hebrew} `, ' 12 ')), `${hebrew}\n12`);
assert.equal(storyItem(q('Q', 'x'.repeat(3000))).length, STORY_ITEM_MAX);

// Every draftIdea string exists in both languages.
const i18n = readFileSync(fileURLToPath(new URL('./i18n.ts', import.meta.url)), 'utf8');
const blocks = [...i18n.matchAll(/\n  draftIdea: \{\n([\s\S]*?)\n  \},/g)].map((m) =>
  [...m[1].matchAll(/^ {4}(\w+):/gm)].map((k) => k[1]).sort(),
);
assert.equal(blocks.length, 2, 'draftIdea block in en and he');
assert.deepEqual(blocks[0], blocks[1]);
assert.ok(!/[A-Za-z]{3,}/.test(i18n.split('\n  draftIdea: {')[2].split('\n  },')[0].replace(/\bAI\b|\w+:/g, '')),
  'Hebrew draftIdea strings have no English words');

console.log('draftIdea tests passed');
