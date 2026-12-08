/**
 * Idea backlog helpers (prompt 56).
 * Run: node --experimental-strip-types ./src/ideas.test.mjs
 */
import assert from 'node:assert/strict';
import {
  createIdeaPayload,
  filterIdeas,
  ideaItems,
  ideaSuggestions,
  isIdeaDirty,
  nonIdeaItems,
  postTabCounts,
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

console.log('ideas.test.mjs: ok');
