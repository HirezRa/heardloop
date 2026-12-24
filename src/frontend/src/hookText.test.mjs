import assert from 'node:assert/strict';
import { test } from 'node:test';
import { ratePercent, replaceOpening } from './hookText.ts';

test('replaces only the first sentence', () => {
  assert.equal(replaceOpening('Old start. The rest stays.', 'New hook!'), 'New hook! The rest stays.');
  assert.equal(replaceOpening('Old line\nSecond line', 'New'), 'New\nSecond line');
  assert.equal(replaceOpening('Really?! Then more.', 'Why?'), 'Why? Then more.');
});

test('a post without a sentence end keeps its text below the opening', () => {
  assert.equal(replaceOpening('no punctuation here', 'Hook.'), 'Hook.\n\nno punctuation here');
});

test('empty cases', () => {
  assert.equal(replaceOpening('', 'Hook.'), 'Hook.');
  assert.equal(replaceOpening('   ', 'Hook.'), 'Hook.');
  assert.equal(replaceOpening('Only one sentence.', 'Hook.'), 'Hook.');
  assert.equal(replaceOpening('Keep me.', '  '), 'Keep me.');
});

test('Hebrew sof pasuq ends a sentence', () => {
  const he = '\u05e9\u05dc\u05d5\u05dd\u05c3 \u05e2\u05d5\u05d3';
  assert.equal(replaceOpening(he, 'Hi.'), 'Hi. \u05e2\u05d5\u05d3');
});

test('rate as percent', () => {
  assert.equal(ratePercent(0.08), '8.0%');
  assert.equal(ratePercent(0.0123), '1.2%');
  assert.equal(ratePercent(null), null);
  assert.equal(ratePercent(Number.NaN), null);
});
