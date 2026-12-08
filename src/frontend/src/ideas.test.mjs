/**
 * Idea backlog helpers (prompts 56–57).
 * Run: node --experimental-strip-types ./src/ideas.test.mjs
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import {
  createIdeaPayload,
  filterIdeas,
  ideaActionAria,
  ideaCaptureError,
  ideaFiltersActive,
  ideaItems,
  ideaSuggestions,
  isIdeaDirty,
  nonIdeaItems,
  postTabCounts,
  showIdeaFilterRow,
} from './ideas.ts';

assert.deepEqual(postTabCounts([]), { posts: 0, ideas: 0 });
assert.deepEqual(
  postTabCounts([{ status: 'idea' }, { status: 'draft' }, { status: 'published' }, { status: 'idea' }]),
  { posts: 2, ideas: 2 },
);

const now = '2026-12-08T10:00:00Z';
const earlier = '2026-12-08T09:00:00Z';
const ideas = ideaItems([
  { id: '1', status: 'draft', body: 'd', created_at: now, idea_topic: null, idea_format: null },
  { id: '2', status: 'idea', body: 'newer', created_at: now, idea_topic: 'pricing', idea_format: 'story' },
  { id: '3', status: 'idea', body: 'older', created_at: earlier, idea_topic: null, idea_format: 'list' },
]);
assert.equal(ideas.length, 2);
assert.equal(ideas[0].id, '2');
assert.equal(nonIdeaItems([{ status: 'idea' }, { status: 'draft' }]).length, 1);

const payload = createIdeaPayload({ body: '  note  ', idea_topic: ' pricing ', idea_format: '' });
assert.equal(payload.as_idea, true);
assert.equal(payload.body, '  note  ');
assert.equal(payload.idea_topic, 'pricing');
assert.equal(payload.idea_format, null);
assert.deepEqual(payload.media_ids, []);

assert.equal(isIdeaDirty(null, { body: '', idea_topic: '', idea_format: '' }), false);
assert.equal(isIdeaDirty(null, { body: 'x', idea_topic: '', idea_format: '' }), true);
assert.equal(
  isIdeaDirty(
    { body: 'x', idea_topic: null, idea_format: null },
    { body: 'x', idea_topic: '', idea_format: '' },
  ),
  false,
);
assert.equal(
  isIdeaDirty(
    { body: 'x', idea_topic: null, idea_format: null },
    { body: 'y', idea_topic: '', idea_format: '' },
  ),
  true,
);

const sugg = ideaSuggestions(ideas);
assert.deepEqual(sugg.topics, ['pricing']);
assert.ok(sugg.formats.includes('story') && sugg.formats.includes('list'));

assert.equal(filterIdeas(ideas, 'newer', '', '').length, 1);
assert.equal(filterIdeas(ideas, '', 'pricing', '').length, 1);
assert.equal(filterIdeas(ideas, '', '', 'list').length, 1);

assert.equal(showIdeaFilterRow(5), false);
assert.equal(showIdeaFilterRow(6), true);
assert.equal(ideaFiltersActive('', '', ''), false);
assert.equal(ideaFiltersActive('q', '', ''), true);
assert.equal(ideaFiltersActive('', 't', ''), true);
assert.equal(ideaCaptureError('  ', 'Write the idea'), 'Write the idea');
assert.equal(ideaCaptureError('ok', 'Write the idea'), null);
assert.equal(ideaActionAria('Promote', 'short'), 'Promote: short');
assert.equal(
  ideaActionAria('Promote', 'abcdefghijklmnopqrstuvwxyz0123456789ABCDEFG'),
  'Promote: abcdefghijklmnopqrstuvwxyz0123456789ABCD…',
);

const tabSrc = readFileSync(fileURLToPath(new URL('./IdeasTab.tsx', import.meta.url)), 'utf8');
assert.ok(!tabSrc.includes('status-idea'), 'ideas tab must not render the idea status badge');
assert.ok(tabSrc.includes('askConfirm'), 'delete must ask to confirm');
assert.ok(tabSrc.includes('danger-btn'), 'delete uses danger-btn');
assert.ok(tabSrc.includes('ideaCaptureError'), 'empty add uses capture error helper');
assert.ok(tabSrc.includes('showIdeaFilterRow'), 'filter row gated by helper');

const postsSrc = readFileSync(fileURLToPath(new URL('./Posts.tsx', import.meta.url)), 'utf8');
assert.ok(postsSrc.includes("view !== 'ideas'"), 'hide New idea while on the ideas tab');

console.log('ideas.test.mjs: ok');
