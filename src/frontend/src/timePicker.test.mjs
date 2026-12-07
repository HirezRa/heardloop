/**
 * Schedule time picker helpers (#117).
 * Run: node --experimental-strip-types ./src/timePicker.test.mjs
 */
import assert from 'node:assert/strict';
import { COMMON_TIMES, addMinutes, parseHhMm, snapMinute } from './timePickerMath.ts';

assert.deepEqual(parseHhMm('09:30'), { h: 9, m: 30 });
assert.equal(snapMinute(0), 0);
assert.equal(snapMinute(3), 5);
assert.equal(snapMinute(7), 5);
assert.equal(snapMinute(58), 55);

assert.equal(addMinutes('09:00', 5), '09:05');
assert.equal(addMinutes('09:58', 5), '10:03');
assert.equal(addMinutes('23:55', 5), '00:00');
assert.equal(addMinutes('00:00', -5), '23:55');

assert.ok(COMMON_TIMES.includes('09:00'));
assert.ok(COMMON_TIMES.every((t) => /^\d{2}:\d{2}$/.test(t)));

console.log('ok timePicker');
