/**
 * Settings tab order, groups, and deep-link resolve.
 * Run: node --experimental-strip-types src/frontend/src/settingsTabs.test.mjs
 */
import assert from 'node:assert/strict';
import {
  isLegacyAiDeepLink,
  resolveSettingsTab,
  settingsNavItems,
  visibleSettingsTabs,
} from './settingsTabs.ts';

const ownerTabs = visibleSettingsTabs(true);
assert.deepEqual(ownerTabs, [
  'appearance',
  'security',
  'workspace',
  'members',
  'voiceProfile',
  'ai',
  'webhook',
  'backup',
  'audit',
  'about',
]);

const memberTabs = visibleSettingsTabs(false);
assert.deepEqual(memberTabs, [
  'appearance',
  'security',
  'workspace',
  'members',
  'voiceProfile',
  'about',
]);
assert.equal(resolveSettingsTab('voiceProfile', false), 'voiceProfile');

const ownerNav = settingsNavItems(true);
assert.equal(ownerNav[0].type, 'group');
assert.equal(ownerNav[0].id, 'personal');
assert.deepEqual(
  ownerNav.filter((i) => i.type === 'tab').map((i) => i.id),
  ownerTabs,
);
assert.ok(ownerNav.some((i) => i.type === 'group' && i.id === 'connections'));

const memberNav = settingsNavItems(false);
assert.ok(!memberNav.some((i) => i.type === 'group' && i.id === 'connections'));
assert.ok(memberNav.some((i) => i.type === 'group' && i.id === 'system'));
assert.deepEqual(
  memberNav.filter((i) => i.type === 'tab').map((i) => i.id),
  memberTabs,
);

assert.equal(resolveSettingsTab('ai', true), 'ai');
assert.equal(resolveSettingsTab('backup', true), 'backup');
assert.equal(resolveSettingsTab('ai', false), 'appearance');
assert.equal(resolveSettingsTab('backup', false), 'appearance');
assert.equal(resolveSettingsTab('about', true, { hash: '#ai-check' }), 'ai');
assert.equal(resolveSettingsTab('about', true, { aiQuery: '1' }), 'ai');
assert.equal(resolveSettingsTab('about', false, { hash: '#ai-check' }), 'appearance');
assert.equal(resolveSettingsTab('nope', true), 'appearance');
assert.equal(resolveSettingsTab(null, true), 'appearance');
assert.ok(isLegacyAiDeepLink('about', { hash: 'ai-check' }));
assert.ok(!isLegacyAiDeepLink('ai', { hash: 'ai-check' }));

console.log('ok settingsTabs order + resolve');
