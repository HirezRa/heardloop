import assert from 'node:assert/strict';
import { test } from 'node:test';
import { hourRange } from './whatWorkedText.ts';

test('hour blocks', () => {
  assert.deepEqual(hourRange('9', 3), ['09:00', '11:59']);
  assert.deepEqual(hourRange('0', 3), ['00:00', '02:59']);
  assert.deepEqual(hourRange('21', 3), ['21:00', '23:59']);
  assert.deepEqual(hourRange('22', 3), ['22:00', '23:59']);
});

test('bad keys', () => {
  assert.equal(hourRange('x', 3), null);
  assert.equal(hourRange('24', 3), null);
  assert.equal(hourRange('9', 0), null);
});
