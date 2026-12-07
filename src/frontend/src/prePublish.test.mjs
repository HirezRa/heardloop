/**
 * Pre-publish checklist (#80).
 * Run: node --experimental-strip-types ./src/prePublish.test.mjs
 */
import assert from 'node:assert/strict';
import {
  SEE_MORE_AT,
  findForeignWordsInPost,
  mixedDirectionLineCount,
  prePublishWarnings,
} from './prePublish.ts';

assert.equal(SEE_MORE_AT, 210);

assert.deepEqual(prePublishWarnings(''), []);
assert.deepEqual(prePublishWarnings('   \n'), []);

const shortOk = 'Hello world #a #b #c';
assert.ok(!prePublishWarnings(shortOk).some((w) => w.code === 'hashtags_few'));
assert.ok(prePublishWarnings('Hello #only').some((w) => w.code === 'hashtags_few'));
assert.ok(
  prePublishWarnings('x #a #b #c #d #e #f').some((w) => w.code === 'hashtags_many' && w.count === 6),
);

assert.ok(prePublishWarnings('See https://example.com #a #b #c').some((w) => w.code === 'link_in_body'));

const longNoBreak = 'a'.repeat(SEE_MORE_AT + 20) + ' #a #b #c';
assert.ok(prePublishWarnings(longNoBreak).some((w) => w.code === 'hook_see_more'));
const longWithBreak = 'Hook line.\n' + 'b'.repeat(SEE_MORE_AT) + ' #a #b #c';
assert.ok(!prePublishWarnings(longWithBreak).some((w) => w.code === 'hook_see_more'));

const mixed = '\u05e9\u05dc\u05d5\u05dd Hello';
assert.equal(mixedDirectionLineCount(mixed), 1);
assert.equal(mixedDirectionLineCount('\u200f' + mixed), 0);
assert.ok(prePublishWarnings(mixed + ' #a #b #c').some((w) => w.code === 'mixed_direction'));

const withArabic = 'Hello \u0645\u0631\u062d\u0628\u0627 #a #b #c';
const foreign = findForeignWordsInPost(withArabic);
assert.ok(foreign.some((w) => /[\u0600-\u06FF]/.test(w)));
assert.ok(prePublishWarnings(withArabic).some((w) => w.code === 'foreign_script'));

const heBody = '\u05e9\u05dc\u05d5\u05dd \u05e2\u05d5\u05dc\u05dd #a #b #c';
assert.equal(findForeignWordsInPost(heBody).length, 0);

assert.ok(
  prePublishWarnings('We guarantee results #a #b #c', { neverSay: ['guarantee'] }).some(
    (w) => w.code === 'never_say' && w.words.includes('guarantee'),
  ),
);

assert.ok(
  prePublishWarnings('We grew 42% this year #a #b #c', { storyBankNumbers: ['10'] }).some(
    (w) => w.code === 'unknown_number' && w.numbers.includes('42'),
  ),
);
assert.ok(
  !prePublishWarnings('We grew 42% this year #a #b #c', { storyBankNumbers: ['42'] }).some(
    (w) => w.code === 'unknown_number',
  ),
);

console.log('ok prePublish');
