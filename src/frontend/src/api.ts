import type { UiPrefs } from './prefs';

export type HealthState = 'checking' | 'healthy' | 'unhealthy' | 'offline';
export type Role = 'owner' | 'editor' | 'approver' | 'viewer';

export interface Me {
  user: { id: string; email: string; display_name: string; locale: string };
  memberships: { workspace_id: string; workspace_name: string; role: Role }[];
  csrf_token: string;
  mfa_enabled: boolean;
  ui_prefs: UiPrefs;
  /** The owner configured an AI server (AI_BASE_URL / AI_MODEL): the editor shows the assistant. */
  ai_assist?: boolean;
  /** host[:port] of the AI server: shown next to the assistant so writers know where the text goes. */
  ai_host?: string | null;
}

export interface MfaChallenge {
  mfa_required: true;
  csrf_token: string;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    public detail: string,
    /** Structured error body when the server sends `detail` as an object ({ code, ... }). */
    public info?: Record<string, unknown>,
    /** Seconds from a Retry-After response header (429), when present. */
    public retryAfter?: number,
  ) {
    super(`${status} ${detail}`);
  }
}

/** `detail` is a code string, or an object with a `code` plus context (e.g. post_not_found). */
function detailOf(data: { detail?: unknown }, fallback: string): { detail: string; info?: Record<string, unknown> } {
  const d = data.detail;
  if (typeof d === 'string') return { detail: d };
  if (d && typeof d === 'object' && typeof (d as { code?: unknown }).code === 'string') {
    return { detail: (d as { code: string }).code, info: d as Record<string, unknown> };
  }
  return { detail: fallback };
}

let csrfToken = '';

/** Every request: same-origin cookie, client header, CSRF token on unsafe methods. */
export async function request<T>(
  method: string,
  path: string,
  body?: unknown,
  onHeaders?: (headers: Headers) => void,
): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json', 'X-Requested-With': 'heardloop' };
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  if (method !== 'GET' && csrfToken) headers['X-CSRF-Token'] = csrfToken;
  const res = await fetch(path, {
    method,
    headers,
    credentials: 'same-origin',
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    let detail = res.statusText;
    let info: Record<string, unknown> | undefined;
    try {
      ({ detail, info } = detailOf((await res.json()) as { detail?: unknown }, detail));
    } catch {
      /* body was not JSON */
    }
    const rawRetry = res.headers.get('Retry-After');
    const parsed = rawRetry != null ? Number.parseInt(rawRetry, 10) : NaN;
    const retryAfter = Number.isFinite(parsed) && parsed > 0 ? parsed : undefined;
    throw new ApiError(res.status, detail, info, retryAfter);
  }
  onHeaders?.(res.headers);
  return (res.status === 204 ? undefined : await res.json()) as T;
}

/** Step 1. Returns the user, or a challenge when a second factor is required. */
export async function login(email: string, password: string): Promise<Me | MfaChallenge> {
  const res = await request<Me | MfaChallenge>('POST', '/api/v1/auth/login', { email, password });
  csrfToken = res.csrf_token;
  return res;
}

/** Drops RTL bidi marks / spaces browsers insert into ltr fields on a dir=rtl page. */
export function sanitizeMfaCode(code: string): string {
  return code.replace(/[\u200e\u200f\u202a-\u202e\s]/g, '').trim();
}

/** Step 2: 6-digit code from the authenticator app, or a recovery code. */
export async function verifyMfa(code: string): Promise<Me> {
  const me = await request<Me>('POST', '/api/v1/auth/mfa/verify', { code: sanitizeMfaCode(code) });
  csrfToken = me.csrf_token;
  return me;
}

export const mfaSetup = (password: string) =>
  request<{ secret: string; otpauth_uri: string }>('POST', '/api/v1/auth/mfa/setup', { password });
export const mfaEnable = (code: string) =>
  request<{ recovery_codes: string[] }>('POST', '/api/v1/auth/mfa/enable', { code: sanitizeMfaCode(code) });
export const mfaRegenerateCodes = (password: string, code: string) =>
  request<{ recovery_codes: string[] }>('POST', '/api/v1/auth/mfa/recovery-codes', {
    password,
    code: sanitizeMfaCode(code),
  });
export const mfaDisable = (password: string, code: string) =>
  request<void>('POST', '/api/v1/auth/mfa/disable', { password, code: sanitizeMfaCode(code) });

/** Returns null when not logged in. */
export async function fetchMe(): Promise<Me | null> {
  try {
    const me = await request<Me>('GET', '/api/v1/auth/me');
    csrfToken = me.csrf_token;
    return me;
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) return null;
    throw err;
  }
}

export async function logout(): Promise<void> {
  try {
    await request<void>('POST', '/api/v1/auth/logout');
  } finally {
    csrfToken = '';
  }
}

/** Calls GET /api/v1/health. Never throws. */
export async function fetchHealth(signal?: AbortSignal): Promise<HealthState> {
  try {
    const res = await fetch('/api/v1/health', { signal, headers: { Accept: 'application/json' } });
    if (res.status === 503) return 'unhealthy';
    if (!res.ok) return 'offline';
    const body = (await res.json()) as { status?: string };
    return body.status === 'healthy' ? 'healthy' : 'unhealthy';
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') return 'checking';
    return 'offline';
  }
}

// ---- Workspace settings, members, audit ----

export interface WorkspaceSettings {
  workspace_id: string;
  name: string;
  time_zone: string;
  require_approval: boolean;
  weekly_digest: boolean;
  can_edit: boolean;
}

export interface Member {
  user_id: string;
  email: string;
  display_name: string;
  role: Role;
}

export interface AuditEntry {
  id: number;
  at: string;
  action: string;
  entity: string;
  entity_id: string | null;
  actor_name: string | null;
  ip_address: string | null;
  changes: Record<string, unknown> | null;
}

const ws = (id: string) => `/api/v1/workspaces/${encodeURIComponent(id)}`;

export const getSettings = (id: string) => request<WorkspaceSettings>('GET', `${ws(id)}/settings`);
export const updateSettings = (
  id: string,
  patch: Partial<Pick<WorkspaceSettings, 'name' | 'time_zone' | 'require_approval' | 'weekly_digest'>>,
) =>
  request<WorkspaceSettings>('PATCH', `${ws(id)}/settings`, patch);

export interface VoiceProfile {
  voice: string;
  audience: string;
  story_bank: string[];
  topics: string[];
  never_say: string[];
  private_notes: string;
  share_what_worked: boolean;
  is_empty: boolean;
  can_edit: boolean;
  ai_is_cloud: boolean;
  updated_at: string | null;
}

export type VoiceProfileUpdate = {
  voice: string;
  audience: string;
  story_bank: string[];
  topics: string[];
  never_say: string[];
  private_notes: string;
  share_what_worked: boolean;
};

export const getVoiceProfile = (id: string) =>
  request<VoiceProfile>('GET', `${ws(id)}/voice-profile`);
export const saveVoiceProfile = (id: string, body: VoiceProfileUpdate) =>
  request<VoiceProfile>('PUT', `${ws(id)}/voice-profile`, body);

export type VoiceWizardKey = 'audience' | 'goal' | 'tone' | 'topics' | 'avoid' | 'story';
export type VoiceWizardAnswers = Record<VoiceWizardKey, string>;
export interface VoiceWizardDraft {
  voice: string;
  audience: string;
  topics: string[];
  never_say: string[];
  story_bank: string[];
  source: 'ai' | 'answers';
  warnings?: string[];
  foreign_words?: string[];
}
/** Onboarding wizard (#84): a profile draft to review. Nothing is stored until it is saved with PUT. */
export const voiceWizardDraft = (
  id: string,
  body: { answers: VoiceWizardAnswers; samples: string[]; use_ai: boolean },
) => request<VoiceWizardDraft>('POST', `${ws(id)}/voice-profile/wizard/draft`, body);

/** The profile as a .zip of Markdown files (no private notes). */
export const voiceProfileExportUrl = (id: string) => `${ws(id)}/voice-profile/export`;

export type ProfileFileKey = 'voice' | 'audience' | 'story_bank' | 'rules';
export type ProfileImportMode = 'skip' | 'merge' | 'replace';

export interface ProfileImportFile {
  key: ProfileFileKey;
  name: string;
  present: boolean;
  changed: boolean;
  diff: { op: 'add' | 'remove' | 'same'; text: string }[];
}

async function postProfileZip<T>(path: string, file: File): Promise<T> {
  const headers: Record<string, string> = {
    Accept: 'application/json',
    'Content-Type': 'application/zip',
    'X-Requested-With': 'heardloop',
  };
  if (csrfToken) headers['X-CSRF-Token'] = csrfToken;
  const res = await fetch(path, { method: 'POST', credentials: 'same-origin', headers, body: file });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      ({ detail } = detailOf((await res.json()) as { detail?: unknown }, detail));
    } catch {
      /* body was not JSON */
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

export const previewVoiceProfileImport = (id: string, file: File) =>
  postProfileZip<{ files: ProfileImportFile[] }>(`${ws(id)}/voice-profile/import/preview`, file);

export const importVoiceProfile = (id: string, file: File, modes: Record<ProfileFileKey, ProfileImportMode>) =>
  postProfileZip<VoiceProfile>(`${ws(id)}/voice-profile/import?${new URLSearchParams(modes).toString()}`, file);

/** Owner only. The newest backup as the backup service recorded it: status, time and sizes, nothing else. */
export interface BackupStatus {
  configured: boolean;
  status: 'ok' | 'failed' | 'unreadable' | null;
  stale: boolean;
  finished_at: string | null;
  age_hours: number | null;
  db_bytes: number;
  media_bytes: number;
  encrypted: boolean;
  error: string | null;
}

export const getBackupStatus = (id: string) => request<BackupStatus>('GET', `${ws(id)}/settings/backup`);

export interface BackupCapabilities {
  instance_owner: boolean;
  recently_requested?: boolean;
  unowned_workspaces?: string[];
}

export const getBackupCapabilities = () => request<BackupCapabilities>('GET', '/api/v1/backup/capabilities');

export interface NightlyBackupSet {
  set_name: string;
  finished_at: string;
  status: string;
  encrypted: boolean;
  db_bytes: number;
  media_bytes: number;
  error: string | null;
}

export const listNightlyBackupSets = () =>
  request<{ sets: NightlyBackupSet[] }>('GET', '/api/v1/backup/nightly-sets');

export const startNightlyRestore = (
  setName: string,
  body: {
    current_password: string;
    mfa_code: string;
    confirm: string;
    passphrase?: string;
  },
) =>
  request<{ id: string }>(
    'POST',
    `/api/v1/backup/nightly-sets/${encodeURIComponent(setName)}/restore`,
    body,
  );

export const startBackupExport = (body: {
  password: string;
  password_confirm: string;
  mfa_code: string;
  current_password: string;
}) => request<{ id: string }>('POST', '/api/v1/backup/exports', body);

export interface BackupExportStatus {
  status: 'running' | 'ready' | 'failed' | string;
  bytes_done: number;
  error: string | null;
  filename: string | null;
}

export const getBackupExportStatus = (id: string) =>
  request<BackupExportStatus>('GET', `/api/v1/backup/exports/${encodeURIComponent(id)}`);

/** Cookie-authenticated download of a ready export; returns the saved filename. */
export async function downloadBackupExport(id: string): Promise<string> {
  const headers: Record<string, string> = { 'X-Requested-With': 'heardloop' };
  if (csrfToken) headers['X-CSRF-Token'] = csrfToken;
  const res = await fetch(`/api/v1/backup/exports/${encodeURIComponent(id)}/download`, {
    method: 'GET',
    credentials: 'same-origin',
    headers,
  });
  if (!res.ok) {
    let detail = 'error';
    try {
      const body = (await res.json()) as { detail?: unknown };
      detail = typeof body.detail === 'string' ? body.detail : 'error';
    } catch {
      /* ignore */
    }
    throw new ApiError(res.status, detail);
  }
  const blob = await res.blob();
  const match = /filename="([^"]+)"/i.exec(res.headers.get('Content-Disposition') || '');
  const filename = match?.[1] || 'heardloop-backup.hlbackup';
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
  return filename;
}

export const requestBackupRunNow = (body: { current_password: string; mfa_code: string }) =>
  request<{ ok: boolean }>('POST', '/api/v1/backup/run-now', body);

export interface RestoreSummary {
  created_at: string;
  app_version: string;
  counts: { workspaces: number; users: number; posts: number; media_files: number };
  db_bytes: number;
  media_bytes: number;
}

export interface RestoreInspect {
  verdict: 'ok' | 'too_new' | 'bad_password' | 'damaged';
  summary: RestoreSummary | null;
  key_differs: boolean;
  required_version: string | null;
}

export interface RestoreStatus {
  step: string;
  status: 'uploaded' | 'inspected' | 'running' | 'done' | 'failed';
  error: string | null;
}

const restoreUrl = (id: string, tail = '') => `/api/v1/backup/restores/${encodeURIComponent(id)}${tail}`;

/** Instance owner. The raw file body goes to the server as one request; progress comes from the browser. */
export function uploadRestoreFile(
  file: File,
  onProgress: (loaded: number, total: number) => void,
  signal?: AbortSignal,
): Promise<{ id: string; size_bytes: number }> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/v1/backup/restores');
    xhr.withCredentials = true;
    xhr.setRequestHeader('X-Requested-With', 'heardloop');
    xhr.setRequestHeader('Content-Type', 'application/octet-stream');
    if (csrfToken) xhr.setRequestHeader('X-CSRF-Token', csrfToken);
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) onProgress(e.loaded, e.total);
    };
    xhr.onload = () => {
      let data: { detail?: unknown } = {};
      try {
        data = JSON.parse(xhr.responseText) as { detail?: unknown };
      } catch {
        /* body was not JSON */
      }
      if (xhr.status >= 200 && xhr.status < 300) resolve(data as unknown as { id: string; size_bytes: number });
      else {
        const { detail, info } = detailOf(data, xhr.statusText);
        reject(new ApiError(xhr.status, detail, info));
      }
    };
    xhr.onerror = () => reject(new ApiError(0, 'network'));
    xhr.onabort = () => reject(new ApiError(0, 'aborted'));
    signal?.addEventListener('abort', () => xhr.abort());
    xhr.send(file);
  });
}

export const inspectRestore = (id: string, password: string) =>
  request<RestoreInspect>('POST', restoreUrl(id, '/inspect'), { password });

export const startRestore = (
  id: string,
  body: { password: string; current_password: string; mfa_code: string; confirm: string },
) => request<{ id: string }>('POST', restoreUrl(id, '/start'), body);

/** Needs no session (a restore ends every session); the id is the secret. Same `request` path, GET. */
export const getRestoreStatus = (id: string) => request<RestoreStatus>('GET', restoreUrl(id, '/status'));

export const discardRestore = (id: string) => request<void>('DELETE', restoreUrl(id));

/** Owner only. Downloadable JSON of workspace settings (no secrets). */
export const settingsExportUrl = (id: string) => `${ws(id)}/settings/export`;

export interface SettingsImportApply {
  workspace: boolean;
  templates: boolean;
  hashtags: boolean;
  audiences: boolean;
  webhook: boolean;
  appearance: boolean;
}

export interface SettingsImportPreview {
  workspace: { field: string; from: unknown; to: unknown }[];
  templates_add: string[];
  templates_update: string[];
  hashtags_add: string[];
  audiences_add: string[];
  audiences_update: string[];
  webhook: 'will_be_set' | 'already_configured' | 'none';
  webhook_query_removed: boolean;
  appearance: boolean;
}

export interface SettingsImportResult {
  applied: SettingsImportApply;
  webhook_secret: string | null;
}

async function postSettingsImport<T>(
  id: string,
  path: 'import/preview' | 'import',
  payload: unknown,
): Promise<T> {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    'X-Requested-With': 'heardloop',
  };
  if (csrfToken) headers['X-CSRF-Token'] = csrfToken;
  const res = await fetch(`${ws(id)}/settings/${path}`, {
    method: 'POST',
    credentials: 'same-origin',
    headers,
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    let detail = 'error';
    try {
      const body = (await res.json()) as { detail?: unknown };
      detail = typeof body.detail === 'string' ? body.detail : 'error';
    } catch {
      /* ignore */
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

export const previewSettingsImport = (id: string, payload: unknown) =>
  postSettingsImport<SettingsImportPreview>(id, 'import/preview', payload);

export const applySettingsImport = (id: string, payload: unknown) =>
  postSettingsImport<SettingsImportResult>(id, 'import', payload);

export const listMembers = (id: string) => request<Member[]>('GET', `${ws(id)}/members`);
export const addMember = (
  id: string,
  body: { email: string; display_name: string; role: Role; initial_password?: string },
) => request<Member>('POST', `${ws(id)}/members`, body);
export const updateMember = (id: string, userId: string, role: Role) =>
  request<Member>('PATCH', `${ws(id)}/members/${encodeURIComponent(userId)}`, { role });
export const removeMember = (id: string, userId: string) =>
  request<void>('DELETE', `${ws(id)}/members/${encodeURIComponent(userId)}`);
export const anonymiseMember = (id: string, userId: string, code: string) =>
  request<void>('POST', `${ws(id)}/members/${encodeURIComponent(userId)}/anonymise`, { code });

export interface AuditFilter {
  category?: string; // action prefix: post, campaign, auth, member, workspace, linkedin, media
  actor_id?: string;
  since?: string; // ISO 8601 with offset
  until?: string;
  q?: string;
}

export const listAudit = (id: string, beforeId?: number, filter: AuditFilter = {}) => {
  const params = new URLSearchParams({ limit: '50' });
  if (beforeId) params.set('before_id', String(beforeId));
  for (const [k, v] of Object.entries(filter)) if (v) params.set(k, v);
  return request<{ items: AuditEntry[]; next_before_id: number | null }>('GET', `${ws(id)}/audit?${params}`);
};

export const saveUiPrefs = (prefs: UiPrefs) => request<UiPrefs>('PUT', '/api/v1/auth/me/preferences', prefs);

export interface AppUpdateInfo {
  available: boolean;
  latest: string;
  url: string;
  published_at: string | null;
  notes: string;
}

export type AppUpdateStatus =
  | { status: 'disabled' }
  | { status: 'never' }
  | { status: 'current'; checked_at?: string }
  | {
      status: 'newer';
      latest: string;
      url?: string;
      notes?: string;
      published_at?: string | null;
      checked_at?: string;
    }
  | {
      status: 'error';
      error: string;
      checked_at?: string;
      last_ok_at?: string | null;
      last_ok_latest?: string | null;
      update?: AppUpdateInfo;
    };

export interface AppVersion {
  version: string;
  git_sha: string;
  update: AppUpdateInfo | null;
  /** Owners only: honest check state (never claims current after a failed check). */
  update_status: AppUpdateStatus | null;
  /** Owners only: unsafe settings, e.g. development_mode, ai_key_over_http. */
  config_warnings?: string[];
}

export const getAppVersion = () => request<AppVersion>('GET', '/api/v1/version');
export const checkAppVersion = () => request<AppVersion>('POST', '/api/v1/version/check');

/** Owner only. `before` = ISO instant; omit to clear everything. The purge is itself logged. */
export const purgeAudit = (id: string, password: string, before?: string) =>
  request<{ deleted: number }>('POST', `${ws(id)}/audit/purge`, { password, before: before ?? null });

export const changePassword = (current_password: string, new_password: string) =>
  request<void>('POST', '/api/v1/auth/password', { current_password, new_password });

export interface SessionInfo {
  id: string;
  created_at: string;
  last_seen_at: string;
  expires_at: string;
  ip_address: string | null;
  user_agent: string | null;
  current: boolean;
}
/** Your own signed-in devices. */
export const listSessions = () => request<SessionInfo[]>('GET', '/api/v1/auth/sessions');
export const revokeSession = (id: string) => request<void>('DELETE', `/api/v1/auth/sessions/${id}`);
export const revokeOtherSessions = () => request<{ revoked: number }>('POST', '/api/v1/auth/sessions/revoke-others');

// ---- LinkedIn accounts ----

export interface LinkedInAccount {
  id: string;
  display_name: string;
  urn: string;
  type: 'person' | 'organization';
  status: 'active' | 'expired' | 'revoked';
  expires_at: string;
  expiring_soon: boolean;
  needs_reconnect_reason: string | null;
  needs_reconnect_at: string | null;
}

export const listAccounts = (id: string) => request<LinkedInAccount[]>('GET', `${ws(id)}/linkedin/accounts`);
export const startLinkedInConnect = (id: string) =>
  request<{ authorization_url: string }>('POST', `${ws(id)}/linkedin/connect`);
export const disconnectAccount = (id: string, accountId: string) =>
  request<void>('DELETE', `${ws(id)}/linkedin/accounts/${encodeURIComponent(accountId)}`);
export const retryFailedAccountPosts = (id: string, accountId: string) =>
  request<{ count: number; skipped_unapproved: number }>(
    'POST',
    `${ws(id)}/linkedin/accounts/${encodeURIComponent(accountId)}/retry-failed`,
  );

// ---- Posts ----

export type PostStatus =
  | 'idea'
  | 'draft'
  | 'pending_approval'
  | 'approved'
  | 'scheduled'
  | 'publishing'
  | 'published'
  | 'failed';

export interface LinkCard {
  url: string;
  title: string;
  description: string | null;
}

export interface LinkPreview {
  url: string;
  title: string | null;
  description: string | null;
  image_url: string | null;
  site_name: string | null;
}

export interface Post {
  id: string;
  status: PostStatus;
  account_id: string | null;
  account_name: string;
  account_needs_reconnect_reason: string | null;
  campaign_id: string | null;
  audience_id: string | null; // set on the post itself
  effective_audience_id: string | null; // the post's, else its campaign's
  body: string;
  media: { id: string; url: string; mime_type?: string }[];
  link: LinkCard | null;
  version_count: number;
  scheduled_at: string | null;
  published_at: string | null;
  linkedin_post_urn: string | null;
  linkedin_url: string | null;
  external_source: string | null; // 'linkedin_export' for posts created by an analytics import
  idea_topic: string | null;
  idea_format: string | null;
  last_error: string | null;
  last_review_comment: string | null;
  created_at: string;
  updated_at: string;
}

const posts = (id: string) => `${ws(id)}/posts`;
const post = (id: string, postId: string) => `${posts(id)}/${encodeURIComponent(postId)}`;

export interface PostFilter {
  status?: PostStatus;
  campaign_id?: string;
  order?: 'newest' | 'oldest';
  q?: string;
  exclude_ideas?: boolean;
}

export const POST_SEARCH_MAX = 200;

function postQuery(filter: PostFilter): URLSearchParams {
  const q = new URLSearchParams();
  if (filter.order) q.set('order', filter.order);
  if (filter.status) q.set('status', filter.status);
  if (filter.campaign_id) q.set('campaign_id', filter.campaign_id);
  if (filter.q) q.set('q', filter.q);
  if (filter.exclude_ideas) q.set('exclude_ideas', 'true');
  return q;
}

/** One page of up to 100 posts; `next` is the cursor of the following page, or null on the last one. */
export const listPosts = async (id: string, filter: PostFilter = {}, cursor?: string | null) => {
  const q = postQuery(filter);
  q.set('limit', '100');
  if (cursor) q.set('cursor', cursor);
  const page: { items: Post[]; next: string | null } = { items: [], next: null };
  page.items = await request<Post[]>('GET', `${posts(id)}?${q.toString()}`, undefined, (h) => {
    page.next = h.get('X-Next-Cursor');
  });
  return page;
};

export type PostCounts = Record<PostStatus, number>;

/** Posts per status for the same filters as `listPosts`, except status. */
export const countPosts = (id: string, filter: Omit<PostFilter, 'status' | 'order'> = {}) =>
  request<{ counts: PostCounts; total: number }>('GET', `${posts(id)}/counts?${postQuery(filter).toString()}`);
export const getPost = (id: string, postId: string) => request<Post>('GET', post(id, postId));
export const createPost = (
  id: string,
  body: {
    account_id?: string | null;
    body: string;
    media_ids?: string[];
    campaign_id?: string | null;
    audience_id?: string | null;
    link?: LinkCard | null;
    as_idea?: boolean;
    idea_topic?: string | null;
    idea_format?: string | null;
  },
) => request<Post>('POST', posts(id), body);
/** campaign_id / audience_id / link: null removes it; leave the field out to keep the current value. */
export const updatePost = (
  id: string,
  postId: string,
  body: {
    account_id?: string;
    body?: string;
    media_ids?: string[];
    campaign_id?: string | null;
    audience_id?: string | null;
    link?: LinkCard | null;
    idea_topic?: string | null;
    idea_format?: string | null;
  },
) => request<Post>('PATCH', post(id, postId), body);
export const fetchLinkPreview = (id: string, url: string) =>
  request<LinkPreview>('POST', `${posts(id)}/link-preview`, { url });
export type AssistAction =
  | 'improve'
  | 'shorten'
  | 'hook'
  | 'fix'
  | 'hashtags'
  | 'translate_en'
  | 'translate_he'
  | 'reformat';
export type RepurposeMode = 'copy' | 'shorten' | 'translate_en' | 'translate_he' | 'reformat';
export type AssistTone = 'professional' | 'friendly' | 'bold';
export interface AssistResult {
  text: string | null;
  hashtags: string[];
  warnings?: string[];
  foreign_words?: string[];
}
export interface AiModelOption {
  id: string;
  label: string;
}

export interface AiCheckResult {
  ok: boolean;
  code: string | null;
  host: string | null;
  model: string | null;
  http_status: number | null;
  latency_ms: number | null;
  detail: string | null;
  models?: AiModelOption[];
}

/** Owner only: probe the configured AI server (rate-limited). */
export const checkAiConnection = (workspaceId: string) =>
  request<AiCheckResult>(
    'POST',
    `/api/v1/ai/check?workspace_id=${encodeURIComponent(workspaceId)}`,
  );

export type AiProvider = 'ollama' | 'openrouter' | 'openai' | 'anthropic' | 'other';

export interface AiSettingsView {
  source: 'settings' | 'env';
  provider: AiProvider | string | null;
  base_url: string | null;
  model: string | null;
  has_api_key: boolean;
  api_key_last4: string | null;
  configured: boolean;
  host: string | null;
  updated_at: string | null;
  can_edit: boolean;
  instance_owner: boolean;
  unowned_workspaces: string[];
}

export interface AiFormBody {
  provider: string;
  base_url: string;
  model: string;
  api_key?: string | null;
  keep_existing_key?: boolean;
}

export const getAiSettings = () => request<AiSettingsView>('GET', '/api/v1/ai/settings');

export const checkAiForm = (body: AiFormBody) =>
  request<AiCheckResult>('POST', '/api/v1/ai/check', body);

export const listAiModels = (body: AiFormBody) =>
  request<{ models: AiModelOption[]; normalized_url: string }>('POST', '/api/v1/ai/models', body);

export const normalizeAiUrl = (body: Pick<AiFormBody, 'provider' | 'base_url'>) =>
  request<{ url: string }>('POST', '/api/v1/ai/normalize', {
    provider: body.provider,
    base_url: body.base_url,
    model: '',
  });

export const saveAiSettings = (
  body: AiFormBody & {
    mfa_code: string;
    current_password?: string;
    cloud_acknowledged?: boolean;
  },
) => request<AiSettingsView>('PUT', '/api/v1/ai/settings', body);

export const resetAiSettings = (body: { mfa_code: string; current_password: string }) =>
  request<AiSettingsView>('POST', '/api/v1/ai/settings/reset', body);

export const removeAiKey = (body: { mfa_code: string; current_password: string }) =>
  request<AiSettingsView>('POST', '/api/v1/ai/settings/remove-key', body);

/** Optional AI help on the editor text. Nothing is stored; 503 ai_not_configured when the owner has not set it up. */
export const aiAssist = (id: string, action: AssistAction, text: string, tone?: AssistTone) =>
  request<AssistResult>('POST', `${posts(id)}/assist`, tone ? { action, text, tone } : { action, text });
/** Ask before write (#83): 2-3 short questions about facts the idea is missing. Nothing is stored. */
export const draftQuestions = (id: string, idea: string) =>
  request<{ questions: string[] }>('POST', `${posts(id)}/draft-questions`, { idea });
export interface DraftAnswer {
  question: string;
  answer: string;
}
/** A draft text from the idea and the answered questions; the caller decides where it goes. */
export const draftFromIdea = (id: string, idea: string, answers: DraftAnswer[]) =>
  request<AssistResult>('POST', `${posts(id)}/draft-from-idea`, { idea, answers });
/** Append one item to the workspace story bank (duplicates are ignored). */
export const addStoryBankItem = (id: string, item: string) =>
  request<VoiceProfile>('POST', `${ws(id)}/voice-profile/story-bank`, { item });
export type HookTrait = 'question' | 'number' | 'first_person' | 'short' | 'line_break' | 'emoji';
/** A published opening (#85) with the latest numbers of its post. */
export interface Hook {
  post_id: string;
  hook: string;
  traits: HookTrait[];
  published_at: string | null;
  impressions: number | null;
  engagement_rate: number | null;
}
export const hookLibrary = (id: string, limit = 5) =>
  request<{ hooks: Hook[]; total: number; measured: number }>('GET', `${ws(id)}/hooks?limit=${limit}`);
export interface HookSuggestion {
  text: string;
  foreign_words: string[];
  similar: Hook | null;
}
/** Three AI openings for the text, each with the closest measured past opening. Nothing is stored. */
export const suggestHooks = (id: string, text: string) =>
  request<{ suggestions: HookSuggestion[] }>('POST', `${ws(id)}/hooks/suggest`, { text });
export const deletePost = (id: string, postId: string) => request<void>('DELETE', post(id, postId));
export const postAction = (
  id: string,
  postId: string,
  action: 'submit' | 'approve' | 'publish-now' | 'unschedule',
) => request<Post>('POST', `${post(id, postId)}/${action}`);
/** Turn an idea into a draft (#86). Ideas cannot be scheduled or published until then. */
export const promoteIdea = (id: string, postId: string, accountId?: string | null) =>
  request<Post>(
    'POST',
    `${post(id, postId)}/promote`,
    accountId ? { account_id: accountId } : {},
  );
/** New draft from a published post (#87). `copy` works without AI. */
export const repurposePost = (id: string, postId: string, mode: RepurposeMode = 'copy') =>
  request<{ post: Post; warnings: string[]; foreign_words: string[] }>(
    'POST',
    `${post(id, postId)}/repurpose`,
    { mode },
  );
export const rejectPost = (id: string, postId: string, comment: string) =>
  request<Post>('POST', `${post(id, postId)}/reject`, { comment });
/** localTime = "YYYY-MM-DDTHH:mm", interpreted by the server in the workspace time zone. */
export const schedulePost = (id: string, postId: string, localTime: string) =>
  request<Post>('POST', `${post(id, postId)}/schedule`, { local_time: localTime });

export interface PostVersion {
  id: string;
  created_at: string;
  author_id: string;
  author_name: string;
  body: string;
  media_ids: string[];
  link: LinkCard | null;
  is_current: boolean;
  approved: boolean;
}

export interface RestoreResult extends Post {
  warnings: string[];
}

export const listPostVersions = (id: string, postId: string) =>
  request<PostVersion[]>('GET', `${post(id, postId)}/versions`);
export const restorePostVersion = (id: string, postId: string, versionId: string) =>
  request<RestoreResult>('POST', `${post(id, postId)}/versions/${encodeURIComponent(versionId)}/restore`);
export const savePostAsTemplate = (id: string, postId: string, body: { name: string; tags?: string[] }) =>
  request<PostTemplate>('POST', `${post(id, postId)}/save-as-template`, body);

export const MAX_IMAGE_BYTES = 5 * 1024 * 1024;
export const MAX_VIDEO_BYTES = 200 * 1024 * 1024;
export const MIN_VIDEO_BYTES = 75 * 1024;

export interface UploadedMedia {
  id: string;
  url: string;
  mime_type: string;
  size_bytes: number;
}

/**
 * Uploads the raw file (PNG/JPEG/GIF or MP4); the server checks the real type from the bytes.
 * XMLHttpRequest instead of fetch so a 200 MB video can show upload progress.
 */
export function uploadMedia(id: string, file: File, onProgress?: (fraction: number) => void): Promise<UploadedMedia> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', `${ws(id)}/media`);
    xhr.withCredentials = true;
    xhr.setRequestHeader('Content-Type', file.type || 'application/octet-stream');
    xhr.setRequestHeader('X-Requested-With', 'heardloop');
    xhr.setRequestHeader('X-CSRF-Token', csrfToken);
    xhr.setRequestHeader('Accept', 'application/json');
    xhr.upload.onprogress = (e) => {
      if (onProgress && e.lengthComputable) onProgress(e.loaded / e.total);
    };
    xhr.onerror = () => reject(new ApiError(0, 'network'));
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(JSON.parse(xhr.responseText) as UploadedMedia);
        return;
      }
      let detail = xhr.status === 413 ? 'file_too_large' : xhr.statusText; // nginx's own 413 page is HTML
      try {
        const data = JSON.parse(xhr.responseText) as { detail?: unknown };
        if (typeof data.detail === 'string') detail = data.detail;
      } catch {
        /* not JSON */
      }
      reject(new ApiError(xhr.status, detail));
    };
    xhr.send(file);
  });
}

// ---- Hashtag library ----

export interface Hashtags {
  saved: string[];
  recent: string[];
  recommended_max: number;
}
export const getHashtags = (id: string) => request<Hashtags>('GET', `${posts(id)}/hashtags`);
export const saveHashtag = (id: string, tag: string) => request<Hashtags>('POST', `${posts(id)}/hashtags`, { tag });
export const deleteHashtag = (id: string, tag: string) =>
  request<void>('DELETE', `${posts(id)}/hashtags/${encodeURIComponent(tag)}`);

// ---- Campaigns ----

export type CampaignStatus = 'planned' | 'active' | 'completed' | 'archived';

export interface Campaign {
  id: string;
  name: string;
  goal: string | null;
  audience: string | null;
  audience_id: string | null;
  start_date: string | null; // YYYY-MM-DD
  end_date: string | null;
  tags: string[];
  color: string;
  status: CampaignStatus;
  post_counts: Partial<Record<PostStatus, number>>;
  created_at: string;
}

export type CampaignInput = {
  name: string;
  goal: string | null;
  audience: string | null;
  audience_id: string | null;
  start_date: string | null;
  end_date: string | null;
  tags: string[];
  color: string;
  status: CampaignStatus;
};

const campaigns = (id: string) => `${ws(id)}/campaigns`;

export const listCampaigns = (id: string, includeArchived = false) =>
  request<Campaign[]>('GET', `${campaigns(id)}${includeArchived ? '?include_archived=true' : ''}`);
export const createCampaign = (id: string, body: CampaignInput) => request<Campaign>('POST', campaigns(id), body);
export const updateCampaign = (id: string, campaignId: string, body: Partial<CampaignInput>) =>
  request<Campaign>('PATCH', `${campaigns(id)}/${encodeURIComponent(campaignId)}`, body);
export const deleteCampaign = (id: string, campaignId: string) =>
  request<void>('DELETE', `${campaigns(id)}/${encodeURIComponent(campaignId)}`);

// ---- Audiences (markets with their own time zone and weekend) ----

export interface Audience {
  id: string;
  code: string; // short label, e.g. IL, US-E, GLOBAL
  name: string;
  time_zone: string;
  weekend_days: number[]; // 0 = Monday ... 6 = Sunday
  is_default: boolean;
  position: number;
  post_count: number;
  created_at: string;
}

export interface AudiencePreset {
  code: string;
  name: string;
  time_zone: string;
  weekend_days: number[];
}

export type AudienceInput = {
  code: string;
  name: string;
  time_zone: string;
  weekend_days: number[];
  is_default?: boolean;
};

const audiences = (id: string) => `${ws(id)}/audiences`;

export const listAudiences = (id: string) => request<Audience[]>('GET', audiences(id));
export const listAudiencePresets = (id: string) => request<AudiencePreset[]>('GET', `${audiences(id)}/presets`);
export const createAudience = (id: string, body: AudienceInput) => request<Audience>('POST', audiences(id), body);
export const updateAudience = (id: string, audienceId: string, body: Partial<AudienceInput>) =>
  request<Audience>('PATCH', `${audiences(id)}/${encodeURIComponent(audienceId)}`, body);
export const deleteAudience = (id: string, audienceId: string) =>
  request<void>('DELETE', `${audiences(id)}/${encodeURIComponent(audienceId)}`);

// ---- Templates ----

export interface PostTemplate {
  id: string;
  name: string;
  body: string;
  link: LinkCard | null;
  campaign_id: string | null;
  campaign_name: string | null;
  tags: string[];
  created_by: string;
  created_at: string;
  updated_at: string;
  use_count: number;
  archived_at: string | null;
}

export type TemplateInput = {
  name: string;
  body: string;
  link?: LinkCard | null;
  campaign_id?: string | null;
  tags?: string[];
};

export interface TemplateUse {
  body: string;
  link: LinkCard | null;
  campaign_id: string | null;
  hashtags_in_body: string[];
  placeholders_left: string[];
}

const templates = (id: string) => `${ws(id)}/templates`;

export const listTemplates = (id: string, archived = false) =>
  request<PostTemplate[]>('GET', `${templates(id)}${archived ? '?archived=true' : ''}`);
export const getTemplate = (id: string, templateId: string) =>
  request<PostTemplate>('GET', `${templates(id)}/${encodeURIComponent(templateId)}`);
export const createTemplate = (id: string, body: TemplateInput) =>
  request<PostTemplate>('POST', templates(id), body);
export const updateTemplate = (id: string, templateId: string, body: Partial<TemplateInput>) =>
  request<PostTemplate>('PATCH', `${templates(id)}/${encodeURIComponent(templateId)}`, body);
export const archiveTemplate = (id: string, templateId: string) =>
  request<PostTemplate>('POST', `${templates(id)}/${encodeURIComponent(templateId)}/archive`);
export const unarchiveTemplate = (id: string, templateId: string) =>
  request<PostTemplate>('POST', `${templates(id)}/${encodeURIComponent(templateId)}/unarchive`);
export const deleteTemplate = (id: string, templateId: string) =>
  request<void>('DELETE', `${templates(id)}/${encodeURIComponent(templateId)}`);
export const useTemplate = (id: string, templateId: string) =>
  request<TemplateUse>('POST', `${templates(id)}/${encodeURIComponent(templateId)}/use`);

export interface StarterImportResult {
  added: number;
  skipped: number;
  total: number;
}

/** Import the format starter pack. Skips names that already exist (never overwrites). */
export const importStarterTemplates = (id: string) =>
  request<StarterImportResult>('POST', `${templates(id)}/import-starters`);

// ---- Calendar ----

export interface CalendarItem {
  post_id: string;
  status: PostStatus;
  at: string;
  local_time: string; // YYYY-MM-DDTHH:mm in the workspace time zone
  snippet: string;
  account_name: string;
  campaign_id: string | null;
  campaign_name: string | null;
  color: string | null;
  can_reschedule: boolean;
}

export interface PostingStreak {
  streak_weeks: number;
  weeks: string[];
  suggested_format: string;
}

/** start/end: YYYY-MM-DD, inclusive, in the workspace time zone (at most 62 days). */
export const getCalendar = (id: string, start: string, end: string) =>
  request<{
    time_zone: string;
    start: string;
    end: string;
    items: CalendarItem[];
    truncated: boolean;
    streak?: PostingStreak | null;
  }>('GET', `${ws(id)}/calendar?start=${start}&end=${end}`);

// ---- Notifications ----

export interface AppNotification {
  id: string;
  workspace_id: string;
  kind: string;
  post_id: string | null;
  data: Record<string, unknown>;
  created_at: string;
  read_at: string | null;
}

export const listNotifications = () =>
  request<{ items: AppNotification[]; unread: number }>('GET', '/api/v1/notifications?limit=50');
export const unreadNotifications = () => request<{ unread: number }>('GET', '/api/v1/notifications/unread-count');
export const markNotificationRead = (id: string) =>
  request<void>('POST', `/api/v1/notifications/${encodeURIComponent(id)}/read`);
export const markAllNotificationsRead = () => request<void>('POST', '/api/v1/notifications/read-all');
/** What a clear endpoint removes: picked rows, everything, or rows created before an instant (ISO with offset). */
export type ClearTarget<K> = { ids: K[] } | { all: true } | { before: string };
/** Hides notifications from the user's list (kept on the server so reminders are not repeated). */
export const dismissNotifications = (target: ClearTarget<string>) =>
  request<{ dismissed: number }>('POST', '/api/v1/notifications/dismiss', target);
export const getNotificationPrefs = () =>
  request<{ email_notifications: boolean; email_available: boolean }>('GET', '/api/v1/notifications/preferences');
export const setNotificationPrefs = (email_notifications: boolean) =>
  request<{ email_notifications: boolean; email_available: boolean }>('PUT', '/api/v1/notifications/preferences', {
    email_notifications,
  });

// ---- Workspace webhook (owners) ----

export interface WebhookConfig {
  configured: boolean;
  url: string | null;
  include_text: boolean;
  secret: string | null; // only right after create / rotate
}

export interface WebhookDelivery {
  id: number;
  event: string;
  status: 'pending' | 'sent' | 'failed';
  attempts: number;
  last_status_code: number | null;
  last_error: string | null;
  created_at: string;
  sent_at: string | null;
}

const webhook = (id: string) => `${ws(id)}/webhook`;
export const getWebhook = (id: string) => request<WebhookConfig>('GET', webhook(id));
export const saveWebhook = (id: string, url: string, include_text: boolean) =>
  request<WebhookConfig>('PUT', webhook(id), { url, include_text });
export const rotateWebhookSecret = (id: string) => request<WebhookConfig>('POST', `${webhook(id)}/rotate-secret`);
export const deleteWebhook = (id: string) => request<void>('DELETE', webhook(id));
export const testWebhook = (id: string) => request<{ queued: boolean }>('POST', `${webhook(id)}/test`);
export const listWebhookDeliveries = (id: string) => request<WebhookDelivery[]>('GET', `${webhook(id)}/deliveries`);
/** Deletes finished deliveries from the log (queued ones stay). Owners only. */
export const clearWebhookDeliveries = (id: string, target: ClearTarget<number>) =>
  request<{ deleted: number }>('POST', `${webhook(id)}/deliveries/clear`, target);

// ---- Metrics and reports ----

export interface MetricsEntry {
  id: string;
  captured_at: string;
  impressions: number | null;
  reactions: number | null;
  comments: number | null;
  reposts: number | null;
  clicks: number | null;
  saves: number | null;
  followers: number | null;
  // Only filled by LinkedIn exports.
  members_reached: number | null;
  profile_viewers: number | null;
  followers_gained: number | null;
  sends: number | null;
  demographics: Demographic[] | null;
  top: TopFields | null;
  note: string | null;
  source: string; // manual | linkedin_export | api
  recorded_by_name: string | null;
}

export interface Demographic {
  category: string;
  value: string;
  share: number; // 0-1
}

export interface TopFields {
  job_title: string | null;
  location: string | null;
  industry: string | null;
}

export interface ImportResult extends MetricsEntry {
  post_id: string;
  created: boolean;
}

export interface ImportOptions {
  /** ISO 8601 with offset; leave out to let the server use the export day (layout A) or now (layout B). */
  capturedAt?: string;
  createMissing?: boolean;
  accountId?: string;
  text?: string;
  /** The post's address on linkedin.com; the export must belong to that post. */
  postLink?: string;
  /** Activity id read from the export's file name in the browser; the name itself is never sent. */
  fileActivityId?: string;
}

/**
 * Imports one LinkedIn "Post analytics" .xlsx. 404 `post_not_found` carries `info` with
 * { share_id, post_url, published_at_hint } so the UI can offer to create the post.
 */
export async function importMetricsExport(id: string, file: File, opts: ImportOptions = {}): Promise<ImportResult> {
  const form = new FormData();
  form.append('file', file, 'export.xlsx'); // the real file name is never sent
  if (opts.capturedAt) form.append('captured_at', opts.capturedAt);
  if (opts.createMissing) {
    form.append('create_missing', 'true');
    if (opts.accountId) form.append('account_id', opts.accountId);
    if (opts.text?.trim()) form.append('text', opts.text);
  }
  if (opts.postLink?.trim()) form.append('post_link', opts.postLink.trim());
  if (opts.fileActivityId) form.append('file_activity_id', opts.fileActivityId);
  let res: Response;
  try {
    res = await fetch(`${ws(id)}/metrics/import`, {
      method: 'POST',
      headers: { Accept: 'application/json', 'X-Requested-With': 'heardloop', 'X-CSRF-Token': csrfToken },
      credentials: 'same-origin',
      body: form, // the browser adds the multipart boundary
    });
  } catch {
    throw new ApiError(0, 'network');
  }
  if (!res.ok) {
    let detail = res.status === 413 ? 'file_too_large' : res.statusText; // nginx's own 413 page is HTML
    let info: Record<string, unknown> | undefined;
    try {
      ({ detail, info } = detailOf((await res.json()) as { detail?: unknown }, detail));
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, detail, info);
  }
  return (await res.json()) as ImportResult;
}

export type MetricsInput = Partial<
  Pick<MetricsEntry, 'impressions' | 'reactions' | 'comments' | 'reposts' | 'clicks' | 'saves' | 'followers' | 'note'>
> & { captured_at?: string };

export const listMetrics = (id: string, postId: string) => request<MetricsEntry[]>('GET', `${post(id, postId)}/metrics`);
export const addMetrics = (id: string, postId: string, body: MetricsInput) =>
  request<MetricsEntry>('POST', `${post(id, postId)}/metrics`, body);
export const deleteMetrics = (id: string, postId: string, metricId: string) =>
  request<void>('DELETE', `${post(id, postId)}/metrics/${encodeURIComponent(metricId)}`);

export interface ReportPost {
  post_id: string;
  published_at: string;
  snippet: string;
  campaign_id: string | null;
  campaign_name: string | null;
  audience_id: string | null; // the post's, else its campaign's
  audience_code: string | null;
  time_zone: string; // the audience's zone (workspace zone without an audience)
  local_weekday: number; // 0 = Monday, in time_zone
  local_hour: number;
  weekend: boolean; // published on the audience's weekend
  media_kind: 'none' | 'image' | 'video' | 'link';
  impressions: number | null;
  reactions: number | null;
  comments: number | null;
  reposts: number | null;
  clicks: number | null;
  saves: number | null;
  members_reached: number | null;
  followers_gained: number | null;
  engagement: number;
  engagement_rate: number | null;
  measured_at: string | null;
  measured_age_days: number | null; // measured_at - published_at, in days
  off_window: boolean; // old enough, but the measurement is far from the requested window
  preliminary: boolean; // younger than the window: numbers still growing
}

export interface ReportBucket {
  key: string;
  label: string | null;
  posts: number;
  measured: number;
  impressions: number;
  engagement: number;
  members_reached: number;
  followers_gained: number;
  avg_impressions: number | null;
  avg_engagement_rate: number | null;
  weekend: boolean | null; // weekday buckets only
}

/** Weekday/hour buckets of posts that share one clock (one audience, or all posts on the workspace clock). */
export interface ReportTimeGroup {
  key: string; // audience id, 'none' or 'workspace'
  label: string | null; // audience code
  time_zone: string;
  weekend_days: number[];
  posts: number;
  by_weekday: ReportBucket[];
  by_hour: ReportBucket[];
}

export type ReportClock = 'audience' | 'workspace';

export interface Report {
  start: string;
  end: string;
  time_zone: string; // workspace zone: the period's boundaries and posts without an audience
  audience_id: string | null;
  time_zones: string[]; // every zone used for the weekday/hour buckets
  weekend_days: number[]; // the weekend marked in by_weekday
  window_days: number; // measurements are compared at this age (0 = latest)
  window_tolerance_days: number;
  off_window: number; // measured posts old enough for the window, measured far from it
  preliminary: number; // measured posts younger than the window
  totals: ReportBucket;
  trend: ReportBucket[];
  by_campaign: ReportBucket[];
  by_audience: ReportBucket[];
  clock: ReportClock;
  by_time: ReportTimeGroup[]; // never mixes clocks inside one group
  by_weekday: ReportBucket[];
  by_hour: ReportBucket[];
  by_media: ReportBucket[];
  top_posts: ReportPost[];
  unmeasured: ReportPost[];
}

export interface ReportFilter {
  start?: string | null;
  end?: string | null;
  campaignId?: string;
  audienceId?: string;
  windowDays?: number; // 0 = latest measurement; omitted = the server default (7)
  clock?: ReportClock; // weekday/hour per audience zone (default) or all on the workspace clock
}

function reportQuery(f: ReportFilter): URLSearchParams {
  const q = new URLSearchParams();
  if (f.start) q.set('start', f.start);
  if (f.end) q.set('end', f.end);
  if (f.campaignId) q.set('campaign_id', f.campaignId);
  if (f.audienceId) q.set('audience_id', f.audienceId);
  if (f.windowDays !== undefined) q.set('window_days', String(f.windowDays));
  if (f.clock) q.set('clock', f.clock);
  return q;
}

export const getReport = (id: string, f: ReportFilter = {}) => request<Report>('GET', `${ws(id)}/reports?${reportQuery(f)}`);
export const reportCsvUrl = (id: string, f: ReportFilter = {}) =>
  `${ws(id)}/reports/export.csv?${reportQuery({ ...f, campaignId: undefined, clock: undefined })}`; // the CSV has no campaign filter

export interface BestTimeSlot {
  weekday: number; // 0 = Monday, in BestTimes.time_zone
  hour: number;
  posts: number;
  avg_engagement_rate: number;
}
export interface BestTimes {
  time_zone: string; // the audience's zone, or the workspace zone for posts without an audience
  audience_id: string | null;
  days: number;
  window_days: number;
  measured: number;
  min_posts: number;
  slots: BestTimeSlot[];
}
/** Best weekday + hour slots from your own metrics (no AI) for one audience; empty until there is enough data. */
export const getBestTimes = (id: string, audienceId?: string | null) => {
  const q = new URLSearchParams();
  if (audienceId) q.set('audience_id', audienceId);
  return request<BestTimes>('GET', `${ws(id)}/reports/best-times?${q}`);
};

/** One pattern worth testing (#90): `posts` posts with it averaged `avg_engagement_rate` vs `baseline_rate`. */
export interface WhatWorkedLine {
  kind: 'trait' | 'media' | 'hour';
  key: string; // trait key, media kind, or the first local hour of the block
  posts: number;
  avg_engagement_rate: number;
  baseline_rate: number;
}
export interface WhatWorkedSection {
  audience_id: string | null;
  audience_code: string | null;
  time_zone: string;
  posts: number;
  measured: number;
  enough: boolean;
  top_posts: { post_id: string; published_at: string; snippet: string; impressions: number; engagement_rate: number; media_kind: string }[];
  lines: WhatWorkedLine[];
}
export interface WhatWorked {
  days: number;
  window_days: number;
  min_measured: number;
  hour_block: number;
  sections: WhatWorkedSection[];
}
export const getWhatWorked = (id: string, days: 30 | 90, windowDays: number) =>
  request<WhatWorked>('GET', `${ws(id)}/reports/what-worked?days=${days}&window_days=${windowDays}`);
