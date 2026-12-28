import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { appendPage, groupTotals, searchTerm, tabCountsOf } from './postPages.ts';

test('appending a page skips posts already shown', () => {
  const out = appendPage([{ id: 'a' }, { id: 'b' }], [{ id: 'b' }, { id: 'c' }]);
  assert.deepEqual(out.map((p) => p.id), ['a', 'b', 'c']);
});

test('search term is trimmed and free of control characters', () => {
  assert.equal(searchTerm('  100%  '), '100%');
  assert.equal(searchTerm('a\tb'), 'a b');
  assert.equal(searchTerm('   '), '');
});

test('tab and group totals come from the server counts', () => {
  const counts = { idea: 120, draft: 1, scheduled: 2, published: 4 };
  assert.deepEqual(tabCountsOf(counts), { posts: 7, ideas: 120 });
  assert.deepEqual(tabCountsOf({}), { posts: 0, ideas: 0 });
  assert.deepEqual(groupTotals(counts, ''), { working: 3, published: 4 });
  assert.deepEqual(groupTotals(counts, 'draft'), { working: 1, published: 0 });
  assert.deepEqual(groupTotals(counts, 'published'), { working: 0, published: 4 });
});

test('the posts list asks the server for its filters', () => {
  const src = readFileSync(new URL('./Posts.tsx', import.meta.url), 'utf8');
  assert.ok(!src.includes('shortcut:'));
  assert.ok(src.includes('exclude_ideas: true'));
  assert.ok(src.includes('countPosts('));
});
