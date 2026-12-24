/** Settings sub-nav: order, owner gating, deep-link resolve (Prompt 54 / v0.17.5). */

export type SettingsTab =
  | 'appearance'
  | 'security'
  | 'workspace'
  | 'members'
  | 'voiceProfile'
  | 'ai'
  | 'webhook'
  | 'backup'
  | 'audit'
  | 'about';

export type SettingsTabGroup = 'personal' | 'workspaceGroup' | 'connections' | 'system';

export const SETTINGS_TAB_ORDER: readonly SettingsTab[] = [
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
] as const;

export const SETTINGS_OWNER_ONLY: ReadonlySet<SettingsTab> = new Set([
  'ai',
  'webhook',
  'backup',
  'audit',
]);

export const SETTINGS_TAB_GROUPS: readonly { id: SettingsTabGroup; tabs: readonly SettingsTab[] }[] = [
  { id: 'personal', tabs: ['appearance', 'security'] },
  { id: 'workspaceGroup', tabs: ['workspace', 'members', 'voiceProfile'] },
  { id: 'connections', tabs: ['ai', 'webhook'] },
  { id: 'system', tabs: ['backup', 'audit', 'about'] },
];

export type SettingsNavItem =
  | { type: 'group'; id: SettingsTabGroup }
  | { type: 'tab'; id: SettingsTab };

export function visibleSettingsTabs(isOwner: boolean): SettingsTab[] {
  return SETTINGS_TAB_ORDER.filter((id) => isOwner || !SETTINGS_OWNER_ONLY.has(id));
}

export function settingsNavItems(isOwner: boolean): SettingsNavItem[] {
  const visible = new Set(visibleSettingsTabs(isOwner));
  const items: SettingsNavItem[] = [];
  for (const group of SETTINGS_TAB_GROUPS) {
    const tabs = group.tabs.filter((id) => visible.has(id));
    if (tabs.length === 0) continue;
    items.push({ type: 'group', id: group.id });
    for (const id of tabs) items.push({ type: 'tab', id });
  }
  return items;
}

/** Normalize hash to a bare fragment (no leading #). */
function hashName(hash: string | undefined): string {
  if (!hash) return '';
  return hash.startsWith('#') ? hash.slice(1) : hash;
}

/**
 * Resolve ?tab= (and legacy About AI deep links) to a tab the user may see.
 * Non-owners asking for an owner-only tab fall back to appearance.
 */
export function resolveSettingsTab(
  raw: string | null | undefined,
  isOwner: boolean,
  opts?: { hash?: string; aiQuery?: string | null },
): SettingsTab {
  const tabs = visibleSettingsTabs(isOwner);
  const hash = hashName(opts?.hash);
  const legacyAi =
    raw === 'about' && (hash === 'ai-check' || opts?.aiQuery === '1');
  if (legacyAi) {
    return tabs.includes('ai') ? 'ai' : 'appearance';
  }
  if (raw && (SETTINGS_TAB_ORDER as readonly string[]).includes(raw)) {
    const id = raw as SettingsTab;
    return tabs.includes(id) ? id : 'appearance';
  }
  return 'appearance';
}

/** True when the URL still uses the old About→AI deep link shape. */
export function isLegacyAiDeepLink(
  raw: string | null | undefined,
  opts?: { hash?: string; aiQuery?: string | null },
): boolean {
  if (raw !== 'about') return false;
  const hash = hashName(opts?.hash);
  return hash === 'ai-check' || opts?.aiQuery === '1';
}
