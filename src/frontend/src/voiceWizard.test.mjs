/**
 * Voice-profile wizard helpers (#84).
 * Run: node --experimental-strip-types ./src/voiceWizard.test.mjs
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import {
  WIZARD_STEPS,
  emptyProgress,
  hasProgress,
  markSeen,
  parseProgress,
  shouldPromptWizard,
} from './wizardProgress.ts';

assert.equal(parseProgress(null), null);
assert.equal(parseProgress('not json'), null);
assert.equal(parseProgress('42'), null);
assert.deepEqual(parseProgress('{}'), emptyProgress());

const saved = parseProgress(
  JSON.stringify({
    step: 99,
    answers: { tone: 'Plain', audience: 7, extra: 'x' },
    samples: ['a', 'b', 'c', 'd'],
    review: { voice: 'V', source: 'other' },
  }),
);
assert.equal(saved.step, WIZARD_STEPS - 1);
assert.equal(saved.answers.tone, 'Plain');
assert.equal(saved.answers.audience, '');
assert.ok(!('extra' in saved.answers));
assert.deepEqual(saved.samples, ['a', 'b', 'c']);
assert.equal(saved.review.voice, 'V');
assert.equal(saved.review.source, 'answers');
assert.equal(parseProgress(JSON.stringify({ step: -3 })).step, 0);
assert.equal(parseProgress(JSON.stringify({ answers: { tone: 'x'.repeat(5000) } })).answers.tone.length, 1000);

assert.equal(hasProgress(null), false);
assert.equal(hasProgress(emptyProgress()), false);
assert.equal(hasProgress({ ...emptyProgress(), step: 1 }), true);
assert.equal(hasProgress({ ...emptyProgress(), samples: ['', ' x', ''] }), true);

const base = { role: 'owner', workspaceId: 'w1', profileEmpty: true, seen: [] };
assert.equal(shouldPromptWizard(base), true);
assert.equal(shouldPromptWizard({ ...base, role: 'editor' }), true);
assert.equal(shouldPromptWizard({ ...base, role: 'viewer' }), false);
assert.equal(shouldPromptWizard({ ...base, role: 'approver' }), false);
assert.equal(shouldPromptWizard({ ...base, profileEmpty: false }), false);
assert.equal(shouldPromptWizard({ ...base, seen: ['w1'] }), false);
assert.equal(shouldPromptWizard({ ...base, seen: undefined }), true);
assert.equal(shouldPromptWizard({ ...base, workspaceId: undefined }), false);

assert.deepEqual(markSeen(undefined, 'w1'), ['w1']);
assert.deepEqual(markSeen(['w1', 'w2'], 'w1'), ['w2', 'w1']);
assert.equal(markSeen(Array.from({ length: 60 }, (_, i) => `w${i + 10}`), 'w1').length, 50);

// Every voiceWizard string exists in both languages.
const i18n = readFileSync(fileURLToPath(new URL('./i18n.ts', import.meta.url)), 'utf8');
const blocks = [...i18n.matchAll(/\n {2}voiceWizard: \{\n([\s\S]*?)\n {2}\},/g)].map((m) =>
  [...m[1].matchAll(/^ {4}(\w+):/gm)].map((k) => k[1]).sort(),
);
assert.equal(blocks.length, 2, 'voiceWizard block in en and he');
assert.deepEqual(blocks[0], blocks[1]);

console.log('voiceWizard tests passed');
