/**
 * Models list cache (30s) + one Retry-After retry on 429.
 * Run: node --experimental-strip-types src/frontend/src/aiModelListCache.test.mjs
 */
import assert from 'node:assert/strict';
import {
  clearModelsListCache,
  listAiModelsCached,
  listAiModelsWithRetry,
  MODELS_CACHE_TTL_MS,
} from './aiModelListCache.ts';

const body = {
  provider: 'ollama',
  base_url: 'http://192.168.1.10:11434', // privacy-allow: example
  model: 'qwen2.5:7b',
  keep_existing_key: false,
};

clearModelsListCache();

let calls = 0;
const okList = async () => {
  calls += 1;
  return {
    models: Array.from({ length: 11 }, (_, i) => ({ id: `m${i}`, label: `m${i}` })),
    normalized_url: 'http://192.168.1.10:11434', // privacy-allow: example
  };
};

const first = await listAiModelsCached(body, { listFn: okList, now: () => 1_000 });
assert.equal(first.models.length, 11);
assert.equal(calls, 1);

// Immediate second fetch (open card then Check) reuses cache — no second HTTP call.
const second = await listAiModelsCached(body, { listFn: okList, now: () => 1_000 + 5_000 });
assert.equal(second.models.length, 11);
assert.equal(calls, 1);

// After TTL, fetches again.
await listAiModelsCached(body, {
  listFn: okList,
  now: () => 1_000 + MODELS_CACHE_TTL_MS + 1,
});
assert.equal(calls, 2);

// force bypasses cache.
await listAiModelsCached(body, {
  force: true,
  listFn: okList,
  now: () => 1_000 + MODELS_CACHE_TTL_MS + 2,
});
assert.equal(calls, 3);

clearModelsListCache();
let retryCalls = 0;
const sleeps = [];
const flaky = async () => {
  retryCalls += 1;
  if (retryCalls === 1) {
    const err = new Error('429');
    err.status = 429;
    err.retryAfter = 2;
    throw err;
  }
  return { models: [{ id: 'ok', label: 'ok' }], normalized_url: 'http://x' };
};
const recovered = await listAiModelsWithRetry(body, flaky, async (ms) => {
  sleeps.push(ms);
});
assert.equal(retryCalls, 2);
assert.deepEqual(sleeps, [2000]);
assert.equal(recovered.models[0].id, 'ok');

console.log('ok aiModelListCache reuse + 429 retry');
