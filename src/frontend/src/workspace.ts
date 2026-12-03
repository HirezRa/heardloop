import type { Me, Role } from './api';

export type Membership = { workspace_id: string; workspace_name: string; role: Role };

/** Workspace from `?ws=`, then saved `ui_prefs.workspace_id`, then the first membership. */
export function currentMembership(me: Me): Membership | undefined {
  const ids = new Set(me.memberships.map((m) => m.workspace_id));
  const fromUrl = new URLSearchParams(window.location.search).get('ws');
  if (fromUrl && ids.has(fromUrl)) {
    return me.memberships.find((m) => m.workspace_id === fromUrl);
  }
  const pref = me.ui_prefs.workspace_id;
  if (pref && ids.has(pref)) {
    return me.memberships.find((m) => m.workspace_id === pref);
  }
  return me.memberships[0];
}
