/**
 * Model select keeps the saved model after a list refresh; filter shows all when cleared.
 * Run: node --experimental-strip-types src/frontend/src/aiModelPicker.test.mjs
 */
import assert from 'node:assert/strict';
import { afterModelRefresh, filterModels } from './aiModelPicker.ts';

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

const eleven = Array.from({ length: 11 }, (_, i) => ({
  id: `m${i}`,
  label: `model-${i}`,
}));
eleven[3] = { id: 'qwen2.5:7b', label: 'qwen2.5:7b · 7.6B' };
const allVisible = filterModels(eleven, '');
assert.equal(allVisible.length, 11);
const filtered = filterModels(eleven, 'qwen');
assert.equal(filtered.length, 1);
assert.equal(filtered[0].id, 'qwen2.5:7b');
const cleared = filterModels(eleven, '   ');
assert.equal(cleared.length, 11);

console.log('ok aiModelPicker refresh keeps selection; filter shows all when cleared');
