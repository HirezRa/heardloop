/**
 * AI Settings form error mapper (502/503/504 and form-safe copy).
 * Run: node --experimental-strip-types src/frontend/src/aiErrors.test.mjs
 */
import assert from 'node:assert/strict';
import { mapAiFormError } from './aiErrors.ts';

const msgs = {
  slowUpstream: 'SLOW',
  chooseModel: 'CHOOSE',
  unreachable: 'UNREACH',
  tooMany: 'MANY',
  generic: 'GENERIC',
  byDetail: { auth: 'AUTH', invalid_ai_url: 'URL' },
};

assert.equal(mapAiFormError({ status: 504 }, msgs), 'SLOW');
assert.equal(mapAiFormError({ status: 503 }, msgs), 'SLOW');
assert.equal(mapAiFormError({ status: 502 }, msgs), 'SLOW');
assert.equal(mapAiFormError({ network: true }, msgs), 'SLOW');
assert.equal(mapAiFormError({ status: 429 }, msgs), 'MANY');
assert.equal(mapAiFormError({ status: 400, detail: 'not_configured' }, msgs), 'CHOOSE');
assert.equal(mapAiFormError({ status: 400, detail: 'ai_model_required' }, msgs), 'CHOOSE');
assert.equal(mapAiFormError({ status: 502, detail: 'unreachable' }, msgs), 'SLOW');
assert.equal(mapAiFormError({ status: 400, detail: 'unreachable' }, msgs), 'UNREACH');
assert.equal(mapAiFormError({ status: 400, detail: 'timeout' }, msgs), 'UNREACH');
assert.equal(mapAiFormError({ status: 400, detail: 'auth' }, msgs), 'AUTH');
assert.equal(mapAiFormError({ status: 500, detail: 'mystery' }, msgs), 'GENERIC');

console.log('ok aiErrors mapper');
