/**
 * Model select keeps the saved model after a list refresh.
 * Run: node --experimental-strip-types src/frontend/src/aiModelPicker.test.mjs
 */
import assert from 'node:assert/strict';
import { afterModelRefresh } from './aiModelPicker.ts';

const listed = [
  { id: 'a', label: 'a' },
  { id: 'qwen2.5:7b', label: 'qwen2.5:7b · 7.6B' },
  { id: 'gemma4:e4b', label: 'gemma4:e4b' },
];

const kept = afterModelRefresh(listed, 'qwen2.5:7b');
assert.equal(kept.models.length, 3);
assert.equal(kept.model, 'qwen2.5:7b');
assert.equal(kept.manualModel, false);

const unknown = afterModelRefresh(listed, 'custom:local');
assert.equal(unknown.models.length, 3);
assert.equal(unknown.model, 'custom:local');
assert.equal(unknown.manualModel, true);

const empty = afterModelRefresh(listed, '');
assert.equal(empty.model, '');
assert.equal(empty.manualModel, false);

const only = afterModelRefresh([{ id: 'solo', label: 'solo' }], '');
assert.equal(only.model, 'solo');

console.log('ok aiModelPicker refresh keeps selection');
