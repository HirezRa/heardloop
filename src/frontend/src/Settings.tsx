import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from 'react';
import {
  addMember,
  anonymiseMember,
  ApiError,
  changePassword,
  fetchMe,
  applySettingsImport,
  downloadBackupExport,
  getBackupCapabilities,
  getBackupExportStatus,
  getBackupStatus,
  listNightlyBackupSets,
  getSettings,
  type NightlyBackupSet,
  previewSettingsImport,
  requestBackupRunNow,
  settingsExportUrl,
  startBackupExport,
  mfaDisable,
  type SettingsImportApply,
  type SettingsImportPreview,
  mfaEnable,
  mfaRegenerateCodes,
  mfaSetup,
  listAudit,
  purgeAudit,
  listMembers,
  listSessions,
  removeMember,
  revokeOtherSessions,
  revokeSession,
  updateMember,
  updateSettings,
  type AuditEntry,
  type AuditFilter,
  type BackupStatus,
  type Me,
  type Member,
  type Role,
  type SessionInfo,
  type AppVersion,
  type WorkspaceSettings,
} from './api';
import QRCode from 'qrcode';
import { LOCALE, t } from './i18n';
import { askConfirm } from './dialogs';
import { ClearPanel } from './ClearTools';
import { publishErrorReasonLabel } from './publishErrors';
import { formatDateTime } from './dates';
import { DateInput } from './DateInputs';
import WebhookSettings from './WebhookSettings';
import AppearanceSettings from './AppearanceSettings';
import AboutSettings from './AboutSettings';
import AiSettings from './AiSettings';
import AudienceSettings from './AudienceSettings';
import VoiceProfileSection from './VoiceProfileSection';
import NightlyRestoreRow from './NightlyRestore';
import RestoreCard from './RestoreBackup';
import { NAV_EVENT, pushUrl, replaceUrl, sectionUrl } from './nav';
import {
  isLegacyAiDeepLink,
  resolveSettingsTab,
  settingsNavItems,
  visibleSettingsTabs,
  type SettingsTab,
} from './settingsTabs';
import { currentMembership } from './workspace';

const ROLES: Role[] = ['owner', 'editor', 'approver', 'viewer'];

function errorText(err: unknown): string {
  if (err instanceof ApiError) {
    const known = (t.errors as Record<string, string>)[err.detail];
    if (known) {
      const names = err.info?.workspaces;
      if (err.detail === 'instance_owner_required' && Array.isArray(names) && names.length > 0) {
        return t.backup.instanceOwnerMissing(names.map(String));
      }
      return known;
    }
    if (err.status === 422) return t.errors.invalid;
  }
  return t.errors.generic;
}

function readSettingsTab(isOwner: boolean): SettingsTab {
  const params = new URLSearchParams(window.location.search);
  return resolveSettingsTab(params.get('tab'), isOwner, {
    hash: window.location.hash,
    aiQuery: params.get('ai'),
  });
}

export default function Settings({
  me,
  onMeChange,
  appVersion,
  onAppVersion,
}: {
  me: Me;
  onMeChange: (me: Me) => void;
  appVersion: AppVersion | null;
  onAppVersion: (v: AppVersion | null) => void;
}) {
  const membership = currentMembership(me);
  const isOwner = membership?.role === 'owner';
  const tabs = useMemo(() => visibleSettingsTabs(isOwner), [isOwner]);
  const navItems = useMemo(() => settingsNavItems(isOwner), [isOwner]);
  const [tab, setTabState] = useState<SettingsTab>(() => readSettingsTab(isOwner));
  // The open tab lives in the address bar (?tab=): Back/Forward, reload and links from e-mails all land on it.
  useEffect(() => {
    const sync = () => {
      const params = new URLSearchParams(window.location.search);
      const raw = params.get('tab');
      const opts = { hash: window.location.hash, aiQuery: params.get('ai') };
      const next = resolveSettingsTab(raw, isOwner, opts);
      if (isLegacyAiDeepLink(raw, opts) && next === 'ai') {
        replaceUrl(sectionUrl('settings', { tab: 'ai' }));
      }
      setTabState(next);
    };
    sync();
    window.addEventListener('popstate', sync);
    window.addEventListener(NAV_EVENT, sync);
    return () => {
      window.removeEventListener('popstate', sync);
      window.removeEventListener(NAV_EVENT, sync);
    };
  }, [isOwner]);
  function setTab(id: SettingsTab) {
    if (id === tab) return;
    pushUrl(sectionUrl('settings', { tab: id }));
    setTabState(id);
  }
  function onTabKeyDown(e: KeyboardEvent<HTMLElement>) {
    const rtl = document.documentElement.dir === 'rtl';
    const prevKey = rtl ? 'ArrowRight' : 'ArrowLeft';
    const nextKey = rtl ? 'ArrowLeft' : 'ArrowRight';
    let nextIndex = -1;
    const i = tabs.indexOf(tab);
    if (e.key === prevKey || e.key === 'ArrowUp') nextIndex = Math.max(0, i - 1);
    else if (e.key === nextKey || e.key === 'ArrowDown') nextIndex = Math.min(tabs.length - 1, i + 1);
    else if (e.key === 'Home') nextIndex = 0;
    else if (e.key === 'End') nextIndex = tabs.length - 1;
    else return;
    e.preventDefault();
    const id = tabs[nextIndex];
    setTab(id);
    const btn = e.currentTarget.querySelector<HTMLElement>(`[data-settings-tab="${id}"]`);
    btn?.focus();
  }
  if (!membership) return <p className="muted">{t.settings.noWorkspace}</p>;
  const wsId = membership.workspace_id;
  return (
    <div className="settings">
      <nav className="subtabs" role="tablist" aria-label={t.settings.tabsLabel} onKeyDown={onTabKeyDown}>
        {navItems.map((item) =>
          item.type === 'group' ? (
            <div key={`g-${item.id}`} className="subtab-group" aria-hidden="true">
              {t.settings.tabGroups[item.id]}
            </div>
          ) : (
            <button
              key={item.id}
              type="button"
              role="tab"
              data-settings-tab={item.id}
              aria-selected={tab === item.id}
              tabIndex={tab === item.id ? 0 : -1}
              className={tab === item.id ? 'active' : ''}
              onClick={() => setTab(item.id)}
            >
              <span className="tab-title">{t.settings.tabs[item.id]}</span>
              <span className="tab-desc">{t.settings.tabDescriptions[item.id]}</span>
            </button>
          ),
        )}
      </nav>
      <div className="stack" role="tabpanel">
        {tab === 'appearance' && <AppearanceSettings me={me} onMeChange={onMeChange} />}
        {tab === 'workspace' && (
          <>
            <WorkspaceSection workspaceId={wsId} />
            <AudienceSettings workspaceId={wsId} canEdit={isOwner} />
          </>
        )}
        {tab === 'members' && <MembersSection workspaceId={wsId} isOwner={isOwner} myId={me.user.id} />}
        {tab === 'voiceProfile' && <VoiceProfileSection workspaceId={wsId} aiOn={!!me.ai_assist} />}
        {tab === 'security' && (
          <>
            <MfaSection enabled={me.mfa_enabled} onChanged={() => fetchMe().then((m) => m && onMeChange(m))} />
            <PasswordSection />
            <SessionsSection />
          </>
        )}
        {tab === 'ai' && isOwner && <AiSettings me={me} onMeChange={onMeChange} />}
        {tab === 'webhook' && isOwner && <WebhookSettings workspaceId={wsId} />}
        {tab === 'backup' && isOwner && (
          <>
            <p className="muted">{t.settings.backupTabIntro}</p>
            <BackupCard workspaceId={wsId} />
            <SettingsTransferCard workspaceId={wsId} onImported={onMeChange} />
          </>
        )}
        {tab === 'audit' && isOwner && <AuditSection workspaceId={wsId} />}
        {tab === 'about' && <AboutSettings me={me} version={appVersion} onVersion={onAppVersion} />}
      </div>
    </div>
  );
}

function Status({ ok, error }: { ok?: string; error?: string }) {
  if (error) return <p className="error" role="alert">{error}</p>;
  if (ok) return <p className="ok" role="status">{ok}</p>;
  return null;
}

const GUIDE_BACKUPS_URL = 'https://github.com/HirezRa/heardloop/blob/main/docs/GUIDE.md#10-backups-and-restore';

const ALL_APPLY: SettingsImportApply = {
  workspace: true,
  templates: true,
  hashtags: true,
  audiences: true,
  webhook: true,
  appearance: true,
};

/** Owner only: export/import workspace settings JSON (no secrets). */
function SettingsTransferCard({
  workspaceId,
  onImported,
}: {
  workspaceId: string;
  onImported: (me: Me) => void;
}) {
  const fileRef = useRef<HTMLInputElement>(null);
  const [payload, setPayload] = useState<Record<string, unknown> | null>(null);
  const [preview, setPreview] = useState<SettingsImportPreview | null>(null);
  const [apply, setApply] = useState<SettingsImportApply>(ALL_APPLY);
  const [secret, setSecret] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ ok?: string; error?: string }>({});
  const [busy, setBusy] = useState(false);

  function resetPreview() {
    setPayload(null);
    setPreview(null);
    setApply(ALL_APPLY);
    if (fileRef.current) fileRef.current.value = '';
  }

  async function onFile(file: File | null) {
    setMsg({});
    setSecret(null);
    if (!file) {
      resetPreview();
      return;
    }
    setBusy(true);
    try {
      const text = await file.text();
      const parsed = JSON.parse(text) as Record<string, unknown>;
      const prev = await previewSettingsImport(workspaceId, parsed);
      setPayload(parsed);
      setPreview(prev);
      setApply(ALL_APPLY);
    } catch (err) {
      resetPreview();
      setMsg({ error: errorText(err) });
    } finally {
      setBusy(false);
    }
  }

  async function doImport() {
    if (!payload || !preview) return;
    setBusy(true);
    setMsg({});
    try {
      const res = await applySettingsImport(workspaceId, { ...payload, apply });
      setSecret(res.webhook_secret);
      setMsg({ ok: t.settings.transfer.success });
      resetPreview();
      const me = await fetchMe();
      if (me) onImported(me);
    } catch (err) {
      setMsg({ error: errorText(err) });
    } finally {
      setBusy(false);
    }
  }

  const tr = t.settings.transfer;
  return (
    <section className="card">
      <h2>{tr.title}</h2>
      <p className="muted">{tr.hint}</p>
      <div className="row gap">
        <a className="link" href={settingsExportUrl(workspaceId)} download>
          {tr.export}
        </a>
        <button type="button" className="button secondary" disabled={busy} onClick={() => fileRef.current?.click()}>
          {tr.import}
        </button>
        <input
          ref={fileRef}
          type="file"
          accept="application/json,.json"
          hidden
          onChange={(e) => void onFile(e.target.files?.[0] ?? null)}
        />
      </div>
      {preview && (
        <div className="stack" style={{ marginTop: '1rem' }}>
          <h3>{tr.previewTitle}</h3>
          <label className="row gap">
            <input
              type="checkbox"
              checked={apply.workspace}
              onChange={(e) => setApply({ ...apply, workspace: e.target.checked })}
            />
            <span>
              {tr.groupWorkspace}
              {preview.workspace.length
                ? `: ${preview.workspace
                    .map((c) => tr.workspaceChange(c.field, String(c.from), String(c.to)))
                    .join('; ')}`
                : ''}
            </span>
          </label>
          <label className="row gap">
            <input
              type="checkbox"
              checked={apply.templates}
              onChange={(e) => setApply({ ...apply, templates: e.target.checked })}
            />
            <span>
              {tr.groupTemplates}: {tr.templatesAdd(preview.templates_add.length)},{' '}
              {tr.templatesUpdate(preview.templates_update.length)}
            </span>
          </label>
          <label className="row gap">
            <input
              type="checkbox"
              checked={apply.hashtags}
              onChange={(e) => setApply({ ...apply, hashtags: e.target.checked })}
            />
            <span>
              {tr.groupHashtags}: {tr.hashtagsAdd(preview.hashtags_add.length)}
            </span>
          </label>
          <label className="row gap">
            <input
              type="checkbox"
              checked={apply.audiences}
              onChange={(e) => setApply({ ...apply, audiences: e.target.checked })}
            />
            <span>
              {tr.groupAudiences}: {tr.audiencesAdd(preview.audiences_add.length)},{' '}
              {tr.audiencesUpdate(preview.audiences_update.length)}
            </span>
          </label>
          <label className="row gap">
            <input
              type="checkbox"
              checked={apply.webhook}
              onChange={(e) => setApply({ ...apply, webhook: e.target.checked })}
            />
            <span>
              {tr.groupWebhook}:{' '}
              {preview.webhook === 'will_be_set'
                ? tr.webhookWillSet
                : preview.webhook === 'already_configured'
                  ? tr.webhookAlready
                  : tr.webhookNone}
              {preview.webhook_query_removed ? ` — ${tr.webhookQueryRemoved}` : ''}
            </span>
          </label>
          <label className="row gap">
            <input
              type="checkbox"
              checked={apply.appearance}
              onChange={(e) => setApply({ ...apply, appearance: e.target.checked })}
            />
            <span>
              {tr.groupAppearance}: {preview.appearance ? tr.appearanceYes : tr.appearanceNo}
            </span>
          </label>
          <div className="row gap">
            <button type="button" className="button" disabled={busy} onClick={() => void doImport()}>
              {tr.apply}
            </button>
            <button type="button" className="button secondary" disabled={busy} onClick={resetPreview}>
              {tr.cancel}
            </button>
          </div>
        </div>
      )}
      {secret && (
        <p>
          <strong>{t.webhook.secretOnce}</strong>
          <pre dir="ltr" className="secret">
            {secret}
          </pre>
        </p>
      )}
      <Status {...msg} />
    </section>
  );
}

function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  const units = ['KB', 'MB', 'GB', 'TB'];
  let value = n / 1024;
  let i = 0;
  while (value >= 1024 && i < units.length - 1) {
    value /= 1024;
    i += 1;
  }
  return `${value.toFixed(value < 10 ? 1 : 0)} ${units[i]}`;
}

/** Owner only: backup status, optional run-now + full download for instance owners. */
function BackupCard({ workspaceId }: { workspaceId: string }) {
  const [data, setData] = useState<BackupStatus | null>(null);
  const [instanceOwner, setInstanceOwner] = useState(false);
  const [unownedWorkspaces, setUnownedWorkspaces] = useState<string[]>([]);
  const [error, setError] = useState('');
  const [runMsg, setRunMsg] = useState('');
  const [runBusy, setRunBusy] = useState(false);
  const [runStepUp, setRunStepUp] = useState(false);

  const [bundlePassword, setBundlePassword] = useState('');
  const [bundleConfirm, setBundleConfirm] = useState('');
  const [showBundlePw, setShowBundlePw] = useState(false);
  const [exportStepUp, setExportStepUp] = useState(false);
  const [exportId, setExportId] = useState<string | null>(null);
  const [exportStatus, setExportStatus] = useState<'idle' | 'running' | 'ready' | 'failed'>('idle');
  const [exportBytes, setExportBytes] = useState(0);
  const [exportError, setExportError] = useState('');
  const [nightlySets, setNightlySets] = useState<NightlyBackupSet[] | null>(null);

  const reloadStatus = useCallback(() => {
    getBackupStatus(workspaceId)
      .then(setData)
      .catch(() => setError(t.backup.loadFailed));
  }, [workspaceId]);

  useEffect(() => {
    reloadStatus();
    getBackupCapabilities()
      .then((c) => {
        setInstanceOwner(c.instance_owner);
        setUnownedWorkspaces(c.unowned_workspaces ?? []);
        if (c.instance_owner) {
          listNightlyBackupSets()
            .then((r) => setNightlySets(r.sets))
            .catch(() => setNightlySets([]));
        } else {
          setNightlySets(null);
        }
      })
      .catch(() => {
        setInstanceOwner(false);
        setUnownedWorkspaces([]);
      });
  }, [reloadStatus]);

  useEffect(() => {
    if (!exportId || exportStatus !== 'running') return;
    let cancelled = false;
    const tick = async () => {
      try {
        const st = await getBackupExportStatus(exportId);
        if (cancelled) return;
        setExportBytes(st.bytes_done);
        if (st.status === 'ready') setExportStatus('ready');
        else if (st.status === 'failed') {
          setExportStatus('failed');
          setExportError(st.error || t.backup.downloadFailed);
        }
      } catch {
        if (!cancelled) {
          setExportStatus('failed');
          setExportError(t.backup.downloadFailed);
        }
      }
    };
    const id = window.setInterval(() => void tick(), 1000);
    void tick();
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, [exportId, exportStatus]);

  let level: 'ok' | 'warn' | 'bad' | null = null;
  let label = '';
  if (data?.configured) {
    if (data.status !== 'ok') {
      level = 'bad';
      label = data.status === 'failed' ? t.backup.failed : t.backup.unreadable;
    } else if (data.stale) {
      level = 'warn';
      label = t.backup.stale;
    } else {
      level = 'ok';
      label = t.backup.ok;
    }
  }

  async function pollUntilFinished(previous: string | null) {
    const deadline = Date.now() + 10 * 60 * 1000;
    while (Date.now() < deadline) {
      await new Promise((r) => setTimeout(r, 3000));
      try {
        const next = await getBackupStatus(workspaceId);
        setData(next);
        if (next.finished_at && next.finished_at !== previous) {
          setRunMsg(t.backup.runNowDone);
          return;
        }
      } catch {
        /* keep polling */
      }
    }
    setRunMsg(t.backup.runNowTimeout);
  }

  async function openRunNowStepUp() {
    setRunMsg('');
    try {
      const caps = await getBackupCapabilities();
      setInstanceOwner(caps.instance_owner);
      setUnownedWorkspaces(caps.unowned_workspaces ?? []);
      if (caps.recently_requested) {
        setRunMsg(t.errors.backup_recently_requested);
        return;
      }
    } catch {
      /* still offer step-up; server enforces the cooldown */
    }
    setRunStepUp(true);
  }

  async function confirmRunNow(accountPassword: string, code: string): Promise<string | null> {
    setRunBusy(true);
    setRunMsg('');
    try {
      const previous = data?.finished_at ?? null;
      await requestBackupRunNow({ current_password: accountPassword, mfa_code: code });
      setRunStepUp(false);
      setRunMsg(t.backup.runNowStarted);
      void pollUntilFinished(previous).finally(() => setRunBusy(false));
      return null;
    } catch (err) {
      setRunBusy(false);
      if (err instanceof ApiError && err.detail === 'backup_recently_requested') {
        setRunStepUp(false);
        setRunMsg(t.errors.backup_recently_requested);
        return null;
      }
      return errorText(err);
    }
  }

  async function confirmExport(accountPassword: string, code: string): Promise<string | null> {
    try {
      const res = await startBackupExport({
        password: bundlePassword,
        password_confirm: bundleConfirm,
        mfa_code: code,
        current_password: accountPassword,
      });
      setExportStepUp(false);
      setExportId(res.id);
      setExportStatus('running');
      setExportBytes(0);
      setExportError('');
      return null;
    } catch (err) {
      return errorText(err);
    }
  }

  const bundleReady =
    bundlePassword.length >= 12 && bundlePassword === bundleConfirm && exportStatus === 'idle';

  return (
    <section className="card backup-card">
      <div className="row-between">
        <h2>{t.backup.title}</h2>
        {level && <span className={`badge backup-${level}`}>{label}</span>}
      </div>
      {data && !data.configured && <p className="muted">{t.backup.none}</p>}
      {data?.configured && data.status === 'unreadable' && <p className="error" role="alert">{t.backup.unreadable}</p>}
      {data?.configured && data.status !== 'unreadable' && data.finished_at && (
        <>
          <p>{t.backup.lastBackup(formatDateTime(new Date(data.finished_at)))}</p>
          {data.status === 'ok' && (
            <p>
              {t.backup.size(formatBytes(data.db_bytes + data.media_bytes))}
              <span className={data.encrypted ? 'badge backup-ok' : 'badge'}>
                {data.encrypted ? t.backup.encrypted : t.backup.notEncrypted}
              </span>
            </p>
          )}
          {data.status === 'failed' && data.error && <p className="error">{t.backup.reason(data.error)}</p>}
        </>
      )}
      {error && <p className="error" role="alert">{error}</p>}

      {!instanceOwner && (
        <p className="muted small">
          {unownedWorkspaces.length > 0
            ? t.backup.instanceOwnerMissing(unownedWorkspaces)
            : t.backup.instanceOwnerOnly}
        </p>
      )}

      {instanceOwner && (
        <>
          <p className="muted small">{t.backup.runNowHint}</p>
          <button type="button" className="button secondary" disabled={runBusy} onClick={() => void openRunNowStepUp()}>
            {t.backup.runNow}
          </button>
          {runMsg && <p className="muted small">{runMsg}</p>}

          <div className="stack" style={{ marginTop: '1.25rem' }}>
            <h3>{t.backup.downloadTitle}</h3>
            <p className="muted">{t.backup.downloadHint}</p>
            <label>
              {t.backup.password}
              <div className="row gap">
                <input
                  type={showBundlePw ? 'text' : 'password'}
                  dir="ltr"
                  autoComplete="new-password"
                  minLength={12}
                  value={bundlePassword}
                  onChange={(e) => setBundlePassword(e.target.value)}
                  disabled={exportStatus === 'running' || exportStatus === 'ready'}
                />
                <button type="button" className="link" onClick={() => setShowBundlePw((v) => !v)}>
                  {showBundlePw ? t.backup.hidePassword : t.backup.showPassword}
                </button>
              </div>
            </label>
            <label>
              {t.backup.passwordConfirm}
              <input
                type={showBundlePw ? 'text' : 'password'}
                dir="ltr"
                autoComplete="new-password"
                minLength={12}
                value={bundleConfirm}
                onChange={(e) => setBundleConfirm(e.target.value)}
                disabled={exportStatus === 'running' || exportStatus === 'ready'}
              />
            </label>
            <p className="muted small">{t.backup.passwordWarning}</p>
            {exportStatus === 'idle' && (
              <button type="button" className="primary" disabled={!bundleReady} onClick={() => setExportStepUp(true)}>
                {t.backup.startDownload}
              </button>
            )}
            {exportStatus === 'running' && (
              <p>
                {t.backup.preparing}{' '}
                <progress max={100} value={Math.min(99, Math.round(exportBytes / 1_000_000))} />
              </p>
            )}
            {exportStatus === 'ready' && exportId && (
              <button
                type="button"
                className="primary"
                onClick={() => {
                  void downloadBackupExport(exportId)
                    .then(() => {
                      setExportStatus('idle');
                      setExportId(null);
                      setBundlePassword('');
                      setBundleConfirm('');
                    })
                    .catch((err) => setExportError(errorText(err)));
                }}
              >
                {t.backup.downloadReady}
              </button>
            )}
            {(exportStatus === 'failed' || exportError) && (
              <p className="error" role="alert">
                {exportError || t.backup.downloadFailed}
              </p>
            )}
          </div>

          <div className="stack" style={{ marginTop: '1.25rem' }}>
            <h3>{t.backup.nightlyTitle}</h3>
            <p className="muted">{t.backup.nightlyHint}</p>
            {nightlySets === null && <p className="muted small">{t.loading}</p>}
            {nightlySets && nightlySets.length === 0 && <p className="muted small">{t.backup.nightlyNone}</p>}
            {nightlySets && nightlySets.length > 0 && (
              <ul className="plain-list">
                {nightlySets.slice(0, 20).map((s) => (
                  <li key={s.set_name}>
                    <bdi dir="ltr">{s.set_name}</bdi>
                    {' · '}
                    {formatDateTime(new Date(s.finished_at))}
                    {' · '}
                    {s.status === 'ok' ? t.backup.ok : t.backup.failed}
                    {s.encrypted ? ` · ${t.backup.encrypted}` : ''}
                    {' · '}
                    {t.backup.size(formatBytes(s.db_bytes + s.media_bytes))}
                    <NightlyRestoreRow set={s} />
                  </li>
                ))}
              </ul>
            )}
          </div>

          <RestoreCard />
        </>
      )}

      <p className="small">
        <a href={GUIDE_BACKUPS_URL} target="_blank" rel="noreferrer noopener">{t.backup.guide}</a>
      </p>

      {runStepUp && (
        <BackupStepUpDialog
          title={t.backup.stepUpTitle}
          busy={runBusy}
          onCancel={() => setRunStepUp(false)}
          onConfirm={confirmRunNow}
        />
      )}
      {exportStepUp && (
        <BackupStepUpDialog
          title={t.backup.stepUpTitle}
          busy={false}
          onCancel={() => setExportStepUp(false)}
          onConfirm={confirmExport}
        />
      )}
    </section>
  );
}

function BackupStepUpDialog({
  title,
  busy,
  onCancel,
  onConfirm,
}: {
  title: string;
  busy: boolean;
  onCancel: () => void;
  onConfirm: (password: string, code: string) => Promise<string | null>;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const [password, setPassword] = useState('');
  const [code, setCode] = useState('');
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const opener = document.activeElement as HTMLElement | null;
    el.showModal();
    return () => opener?.focus?.();
  }, []);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setError('');
    const failure = await onConfirm(password, code.trim());
    setSubmitting(false);
    if (failure) setError(failure);
  }

  return (
    <dialog ref={ref} className="modal" aria-label={title} onClose={onCancel}>
      <form className="form" onSubmit={submit}>
        <h3>{title}</h3>
        <label>
          {t.backup.accountPassword}
          <input
            type="password"
            dir="ltr"
            autoComplete="current-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        <label>
          {t.backup.mfaCode}
          <input
            dir="ltr"
            inputMode="text"
            autoComplete="one-time-code"
            required
            minLength={6}
            maxLength={32}
            value={code}
            onChange={(e) => setCode(e.target.value)}
          />
        </label>
        {error && <p className="error" role="alert">{error}</p>}
        <div className="row-between">
          <button type="button" className="link" onClick={onCancel} disabled={busy || submitting}>
            {t.settings.cancel}
          </button>
          <button type="submit" className="primary" disabled={busy || submitting || password.length < 1 || code.trim().length < 6}>
            {t.mfa.confirm}
          </button>
        </div>
      </form>
    </dialog>
  );
}

function WorkspaceSection({ workspaceId }: { workspaceId: string }) {
  const [data, setData] = useState<WorkspaceSettings | null>(null);
  const [form, setForm] = useState({ name: '', time_zone: '', require_approval: true, weekly_digest: true });
  const [msg, setMsg] = useState<{ ok?: string; error?: string }>({});
  const zones = typeof Intl.supportedValuesOf === 'function' ? Intl.supportedValuesOf('timeZone') : [];

  useEffect(() => {
    getSettings(workspaceId)
      .then((s) => {
        setData(s);
        setForm({ name: s.name, time_zone: s.time_zone, require_approval: s.require_approval, weekly_digest: s.weekly_digest });
      })
      .catch((e) => setMsg({ error: errorText(e) }));
  }, [workspaceId]);

  async function save(e: FormEvent) {
    e.preventDefault();
    setMsg({});
    try {
      const s = await updateSettings(workspaceId, form);
      setData(s);
      setMsg({ ok: t.settings.saved });
    } catch (err) {
      setMsg({ error: errorText(err) });
    }
  }

  if (!data) return <section className="card"><Status {...msg} /></section>;
  const disabled = !data.can_edit;
  return (
    <section className="card">
      <h2>{t.settings.workspace}</h2>
      <form className="form" onSubmit={save}>
        <label>
          {t.settings.name}
          <input value={form.name} maxLength={200} disabled={disabled} onChange={(e) => setForm({ ...form, name: e.target.value })} />
        </label>
        <label>
          {t.settings.timeZone}
          {zones.length ? (
            <select dir="ltr" value={form.time_zone} disabled={disabled} onChange={(e) => setForm({ ...form, time_zone: e.target.value })}>
              {!zones.includes(form.time_zone) && <option value={form.time_zone}>{form.time_zone}</option>}
              {zones.map((z) => (
                <option key={z} value={z}>{z}</option>
              ))}
            </select>
          ) : (
            <input dir="ltr" value={form.time_zone} disabled={disabled} onChange={(e) => setForm({ ...form, time_zone: e.target.value })} />
          )}
        </label>
        <label className="check">
          <input
            type="checkbox"
            checked={form.require_approval}
            disabled={disabled}
            onChange={(e) => setForm({ ...form, require_approval: e.target.checked })}
          />
          {t.settings.requireApproval}
        </label>
        <label className="check">
          <input
            type="checkbox"
            checked={form.weekly_digest}
            disabled={disabled}
            onChange={(e) => setForm({ ...form, weekly_digest: e.target.checked })}
          />
          {t.settings.weeklyDigest}
        </label>
        {!disabled && <button type="submit" className="primary">{t.settings.save}</button>}
        <Status {...msg} />
      </form>
    </section>
  );
}

/** Confirmation + two-step code for "Deactivate and anonymise" (native dialog: focus trap and Escape for free). */
function AnonymiseDialog({
  member,
  onCancel,
  onConfirm,
}: {
  member: Member;
  onCancel: () => void;
  onConfirm: (code: string) => Promise<string | null>;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const [code, setCode] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const opener = document.activeElement as HTMLElement | null;
    el.showModal();
    return () => opener?.focus?.();
  }, []);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError('');
    const failure = await onConfirm(code.trim());
    setBusy(false);
    if (failure) setError(failure);
  }

  return (
    <dialog ref={ref} className="modal" aria-label={t.settings.anonymiseTitle(member.display_name)} onClose={onCancel}>
      <form className="form" onSubmit={submit}>
        <h3>{t.settings.anonymiseTitle(member.display_name)}</h3>
        <p>{t.settings.anonymiseWarning}</p>
        <label>
          {t.settings.anonymiseCode}
          <input
            dir="ltr"
            inputMode="text"
            autoComplete="one-time-code"
            required
            minLength={6}
            maxLength={32}
            value={code}
            onChange={(e) => setCode(e.target.value)}
          />
        </label>
        {error && <p className="error" role="alert">{error}</p>}
        <div className="row-between">
          <button type="button" className="link" onClick={onCancel}>{t.settings.cancel}</button>
          <button type="submit" className="primary danger" disabled={busy || code.trim().length < 6}>
            {t.settings.anonymiseConfirm}
          </button>
        </div>
      </form>
    </dialog>
  );
}

function MembersSection({ workspaceId, isOwner, myId }: { workspaceId: string; isOwner: boolean; myId: string }) {
  const [members, setMembers] = useState<Member[]>([]);
  const [anonymising, setAnonymising] = useState<Member | null>(null);
  const [msg, setMsg] = useState<{ ok?: string; error?: string }>({});
  const [form, setForm] = useState({ email: '', display_name: '', role: 'editor' as Role, initial_password: '' });

  const load = useCallback(() => {
    listMembers(workspaceId).then(setMembers).catch((e) => setMsg({ error: errorText(e) }));
  }, [workspaceId]);
  useEffect(load, [load]);

  async function run(action: () => Promise<unknown>, ok: string) {
    setMsg({});
    try {
      await action();
      setMsg({ ok });
      load();
    } catch (err) {
      setMsg({ error: errorText(err) });
    }
  }

  async function add(e: FormEvent) {
    e.preventDefault();
    await run(
      () => addMember(workspaceId, { ...form, initial_password: form.initial_password || undefined }),
      t.settings.memberAdded,
    );
    setForm({ email: '', display_name: '', role: 'editor', initial_password: '' });
  }

  return (
    <section className="card">
      <h2>{t.settings.members}</h2>
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>{t.settings.name}</th>
              <th>{t.login.email}</th>
              <th>{t.settings.role}</th>
              {isOwner && <th aria-label={t.settings.actions} />}
            </tr>
          </thead>
          <tbody>
            {members.map((m) => (
              <tr key={m.user_id}>
                <td>{m.display_name}</td>
                <td><bdi dir="ltr">{m.email}</bdi></td>
                <td>
                  {isOwner ? (
                    <select
                      value={m.role}
                      aria-label={t.settings.role}
                      onChange={(e) => run(() => updateMember(workspaceId, m.user_id, e.target.value as Role), t.settings.saved)}
                    >
                      {ROLES.map((r) => (
                        <option key={r} value={r}>{t.roles[r]}</option>
                      ))}
                    </select>
                  ) : (
                    t.roles[m.role]
                  )}
                </td>
                {isOwner && (
                  <td className="member-actions">
                    {m.user_id !== myId && (
                      <>
                        <button
                          type="button"
                          className="link"
                          aria-label={t.settings.removeLabel(m.display_name)}
                          onClick={async () => {
                            if (await askConfirm(t.settings.confirmRemove(m.display_name), { danger: true })) {
                              void run(() => removeMember(workspaceId, m.user_id), t.settings.memberRemoved);
                            }
                          }}
                        >
                          {t.settings.remove}
                        </button>
                        <span className="muted" aria-hidden="true">
                          {' · '}
                        </span>
                        <button
                          type="button"
                          className="link danger"
                          aria-label={t.settings.anonymiseLabel(m.display_name)}
                          onClick={() => setAnonymising(m)}
                        >
                          {t.settings.anonymise}
                        </button>
                      </>
                    )}
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {isOwner && (
        <form className="form inline" onSubmit={add}>
          <h3>{t.settings.addMember}</h3>
          <label>
            {t.login.email}
            <input dir="ltr" type="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
          </label>
          <label>
            {t.settings.name}
            <input required maxLength={200} value={form.display_name} onChange={(e) => setForm({ ...form, display_name: e.target.value })} />
          </label>
          <select value={form.role} aria-label={t.settings.role} onChange={(e) => setForm({ ...form, role: e.target.value as Role })}>
            {ROLES.map((r) => (
              <option key={r} value={r}>{t.roles[r]}</option>
            ))}
          </select>
          <label>
            {t.settings.initialPassword}
            <input
              type="password"
              autoComplete="new-password"
              dir="ltr"
              value={form.initial_password}
              onChange={(e) => setForm({ ...form, initial_password: e.target.value })}
            />
          </label>
          <button type="submit" className="primary">{t.settings.add}</button>
          <p className="muted small">{t.settings.initialPasswordHint}</p>
        </form>
      )}
      {anonymising && (
        <AnonymiseDialog
          member={anonymising}
          onCancel={() => setAnonymising(null)}
          onConfirm={async (code) => {
            try {
              await anonymiseMember(workspaceId, anonymising.user_id, code);
            } catch (err) {
              return errorText(err);
            }
            setAnonymising(null);
            setMsg({ ok: t.settings.memberAnonymised });
            load();
            return null;
          }}
        />
      )}
      <Status {...msg} />
    </section>
  );
}

/** "Firefox on Windows" from a user agent; good enough to recognise your own devices. */
function deviceLabel(ua: string | null): string {
  if (!ua) return t.settings.sessionUnknownDevice;
  const browser =
    /Edg\//.test(ua) ? 'Edge' : /OPR\//.test(ua) ? 'Opera' : /Firefox\//.test(ua) ? 'Firefox' : /Chrome\//.test(ua) ? 'Chrome' : /Safari\//.test(ua) ? 'Safari' : '';
  const os = /Windows/.test(ua)
    ? 'Windows'
    : /Android/.test(ua)
      ? 'Android'
      : /iPhone|iPad/.test(ua)
        ? 'iOS'
        : /Mac OS X/.test(ua)
          ? 'macOS'
          : /Linux/.test(ua)
            ? 'Linux'
            : '';
  if (!browser && !os) return ua.slice(0, 60);
  return [browser, os].filter(Boolean).join(' · ');
}

function SessionsSection() {
  const [items, setItems] = useState<SessionInfo[] | null>(null);
  const [msg, setMsg] = useState<{ ok?: string; error?: string }>({});
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    listSessions()
      .then(setItems)
      .catch((e) => setMsg({ error: errorText(e) }));
  }, []);
  useEffect(load, [load]);

  async function signOut(id: string) {
    setBusy(true);
    try {
      await revokeSession(id);
      setMsg({ ok: t.settings.sessionsSignedOut(1) });
    } catch (e) {
      setMsg({ error: errorText(e) });
    } finally {
      setBusy(false);
      load();
    }
  }

  async function signOutOthers() {
    setBusy(true);
    try {
      const { revoked } = await revokeOtherSessions();
      setMsg({ ok: revoked ? t.settings.sessionsSignedOut(revoked) : t.settings.sessionsNone });
    } catch (e) {
      setMsg({ error: errorText(e) });
    } finally {
      setBusy(false);
      load();
    }
  }

  const others = (items ?? []).filter((s) => !s.current).length;
  return (
    <section className="card">
      <h2>{t.settings.sessionsTitle}</h2>
      <p className="muted small">{t.settings.sessionsHint}</p>
      {items && (
        <ul className="sessions">
          {items.map((s) => (
            <li key={s.id}>
              <div>
                <strong>{deviceLabel(s.user_agent)}</strong>
                {s.current && <span className="badge">{t.settings.sessionThis}</span>}
                <div className="muted small">
                  {t.settings.sessionLastSeen}: {formatDateTime(new Date(s.last_seen_at))} · {t.settings.sessionStarted}:{' '}
                  {formatDateTime(new Date(s.created_at))}
                  {s.ip_address && (
                    <>
                      {' · '}
                      <bdi dir="ltr">{s.ip_address}</bdi>
                    </>
                  )}
                </div>
              </div>
              {!s.current && (
                <button type="button" disabled={busy} onClick={() => void signOut(s.id)}>
                  {t.settings.sessionSignOut}
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {items && others === 0 && <p className="muted small">{t.settings.sessionsNone}</p>}
      {others > 0 && (
        <button type="button" className="danger-btn" disabled={busy} onClick={() => void signOutOthers()}>
          {t.settings.sessionsSignOutOthers}
        </button>
      )}
      <Status {...msg} />
    </section>
  );
}

function PasswordSection() {
  const [form, setForm] = useState({ current: '', next: '', repeat: '' });
  const [msg, setMsg] = useState<{ ok?: string; error?: string }>({});

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (form.next !== form.repeat) {
      setMsg({ error: t.settings.passwordMismatch });
      return;
    }
    setMsg({});
    try {
      await changePassword(form.current, form.next);
      setMsg({ ok: t.settings.passwordChanged });
    } catch (err) {
      setMsg({ error: errorText(err) });
    } finally {
      setForm({ current: '', next: '', repeat: '' });
    }
  }

  return (
    <section className="card">
      <h2>{t.settings.myPassword}</h2>
      <form className="form" onSubmit={submit}>
        <label>
          {t.settings.currentPassword}
          <input type="password" dir="ltr" autoComplete="current-password" required value={form.current} onChange={(e) => setForm({ ...form, current: e.target.value })} />
        </label>
        <label>
          {t.settings.newPassword}
          <input type="password" dir="ltr" autoComplete="new-password" required minLength={12} value={form.next} onChange={(e) => setForm({ ...form, next: e.target.value })} />
        </label>
        <label>
          {t.settings.repeatPassword}
          <input type="password" dir="ltr" autoComplete="new-password" required value={form.repeat} onChange={(e) => setForm({ ...form, repeat: e.target.value })} />
        </label>
        <button type="submit" className="primary">{t.settings.changePassword}</button>
        <Status {...msg} />
      </form>
    </section>
  );
}

const ISO_DATE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/;

/** Human-readable audit details: "field: from → to", dates in local time, no raw JSON. */
function formatChanges(changes: Record<string, unknown> | null, fmt: { format: (d: Date) => string }): string {
  if (!changes) return '';
  const show = (key: string, v: unknown): string => {
    if (key === 'reason' && typeof v === 'string') return publishErrorReasonLabel(v);
    if (typeof v === 'string' && ISO_DATE.test(v)) {
      const d = new Date(v);
      return Number.isNaN(d.getTime()) ? v : fmt.format(d);
    }
    if (typeof v === 'boolean') return v ? '✓' : '✗';
    if (v === null || v === undefined) return '-';
    if (typeof v === 'object') return JSON.stringify(v);
    return String(v);
  };
  return Object.entries(changes)
    .map(([key, value]) => {
      const label = (t.auditFields as Record<string, string>)[key] ?? key.replace(/_/g, ' ');
      if (value && typeof value === 'object' && 'from' in value && 'to' in value) {
        const ft = value as { from: unknown; to: unknown };
        return `${label}: ${show(key, ft.from)} ${LOCALE === 'he' ? '←' : '→'} ${show(key, ft.to)}`;
      }
      return `${label}: ${show(key, value)}`;
    })
    .join(' · ');
}

const AUDIT_CATEGORIES = ['post', 'campaign', 'auth', 'member', 'workspace', 'linkedin', 'media', 'audit'] as const;

/** Local "yyyy-mm-dd" day -> ISO instant at the start (or end) of that day in the browser's zone. */
function dayBound(day: string | null, end: boolean): string | undefined {
  if (!day) return undefined;
  const [y, m, d] = day.split('-').map(Number);
  const date = end ? new Date(y, m - 1, d, 23, 59, 59, 999) : new Date(y, m - 1, d, 0, 0, 0, 0);
  return date.toISOString();
}

function AuditSection({ workspaceId }: { workspaceId: string }) {
  const [items, setItems] = useState<AuditEntry[]>([]);
  const [next, setNext] = useState<number | null>(null);
  const [error, setError] = useState('');
  const [members, setMembers] = useState<Member[]>([]);
  const [category, setCategory] = useState('');
  const [actor, setActor] = useState('');
  const [from, setFrom] = useState<string | null>(null);
  const [to, setTo] = useState<string | null>(null);
  const [q, setQ] = useState('');
  const [debouncedQ, setDebouncedQ] = useState('');
  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedQ(q.trim()), 300);
    return () => window.clearTimeout(timer);
  }, [q]);

  const filter = useMemo<AuditFilter>(
    () => ({ category, actor_id: actor, since: dayBound(from, false), until: dayBound(to, true), q: debouncedQ }),
    [category, actor, from, to, debouncedQ],
  );
  const hasFilter = !!(category || actor || from || to || debouncedQ);

  const load = useCallback(
    (before?: number) => {
      listAudit(workspaceId, before, filter)
        .then((page) => {
          setItems((prev) => (before ? [...prev, ...page.items] : page.items));
          setNext(page.next_before_id);
        })
        .catch((e) => setError(errorText(e)));
    },
    [workspaceId, filter],
  );
  useEffect(() => load(), [load]);
  useEffect(() => {
    listMembers(workspaceId).then(setMembers).catch(() => setMembers([]));
  }, [workspaceId]);

  function clearFilters() {
    setCategory('');
    setActor('');
    setFrom(null);
    setTo(null);
    setQ('');
    setDebouncedQ('');
  }

  const fmt = { format: (d: Date) => formatDateTime(d) };
  return (
    <section className="card audit-log">
      <div className="list-heading">
        <h2>{t.settings.audit}</h2>
        <ClearPanel
          hint={t.settings.purgeHint}
          confirmAll={t.settings.purgeConfirmAll}
          confirmBefore={t.settings.purgeConfirmBefore}
          done={t.settings.purged}
          needsPassword
          errorText={errorText}
          onClear={async (mode, before, password) => {
            const res = await purgeAudit(workspaceId, password, mode === 'before' ? (before ?? undefined) : undefined);
            load();
            return res.deleted;
          }}
        />
      </div>
      <div className="audit-filters" role="search">
        <input
          type="search"
          dir="auto"
          placeholder={t.settings.filterText}
          value={q}
          onChange={(e) => setQ(e.target.value)}
          aria-label={t.settings.filterText}
        />
        <select value={category} onChange={(e) => setCategory(e.target.value)} aria-label={t.settings.filterCategory}>
          <option value="">{t.settings.allCategories}</option>
          {AUDIT_CATEGORIES.map((c) => (
            <option key={c} value={c}>
              {t.settings.categories[c]}
            </option>
          ))}
        </select>
        <select value={actor} onChange={(e) => setActor(e.target.value)} aria-label={t.settings.filterPerson}>
          <option value="">{t.settings.everyone}</option>
          {members.map((m) => (
            <option key={m.user_id} value={m.user_id}>
              {m.display_name}
            </option>
          ))}
        </select>
        <div className="field">
          <span>{t.settings.filterFrom}</span>
          <DateInput value={from} onChange={setFrom} label={t.settings.filterFrom} />
        </div>
        <div className="field">
          <span>{t.settings.filterTo}</span>
          <DateInput value={to} onChange={setTo} min={from ?? undefined} label={t.settings.filterTo} />
        </div>
        <button type="button" className="link filter-reset" disabled={!hasFilter} onClick={clearFilters}>
          {t.settings.clearFilters}
        </button>
      </div>
      {items.length === 0 && <p className="muted">{hasFilter ? t.settings.noMatches : t.settings.noEvents}</p>}
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>{t.settings.when}</th>
              <th>{t.settings.who}</th>
              <th>{t.settings.what}</th>
              <th>{t.settings.details}</th>
            </tr>
          </thead>
          <tbody>
            {items.map((e) => (
              <tr key={e.id}>
                <td><bdi dir="ltr">{fmt.format(new Date(e.at))}</bdi></td>
                <td>{e.actor_name ?? '-'}</td>
                <td>{(t.auditActions as Record<string, string>)[e.action] ?? e.action}</td>
                <td className="small">{formatChanges(e.changes, fmt)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {next && (
        <button type="button" className="link" onClick={() => load(next)}>
          {t.settings.loadMore}
        </button>
      )}
      <Status error={error} />
    </section>
  );
}

function RecoveryCodes({ codes, onDone }: { codes: string[]; onDone: () => void }) {
  return (
    <div className="recovery">
      <p><strong>{t.mfa.codesTitle}</strong> {t.mfa.codesHint}</p>
      <ul dir="ltr" className="mono">
        {codes.map((c) => (
          <li key={c}>{c}</li>
        ))}
      </ul>
      <button type="button" className="link" onClick={() => void navigator.clipboard?.writeText(codes.join('\n'))}>
        {t.mfa.copy}
      </button>{' '}
      <button type="button" className="primary" onClick={onDone}>
        {t.mfa.saved}
      </button>
    </div>
  );
}

function MfaSection({ enabled, onChanged }: { enabled: boolean; onChanged: () => void }) {
  const [setup, setSetup] = useState<{ secret: string; qr: string } | null>(null);
  const [codes, setCodes] = useState<string[] | null>(null);
  const [code, setCode] = useState('');
  const [password, setPassword] = useState('');
  const [msg, setMsg] = useState<{ ok?: string; error?: string }>({});

  async function start(e: FormEvent) {
    e.preventDefault();
    setMsg({});
    setCodes(null);
    try {
      const s = await mfaSetup(password);
      const qr = await QRCode.toDataURL(s.otpauth_uri, { margin: 1, width: 200 });
      setSetup({ secret: s.secret, qr });
    } catch (err) {
      setMsg({ error: errorText(err) });
    } finally {
      setPassword('');
    }
  }

  async function confirm(e: FormEvent) {
    e.preventDefault();
    setMsg({});
    try {
      const res = await mfaEnable(code);
      setCodes(res.recovery_codes);
      setSetup(null);
      setMsg({ ok: t.mfa.enabledOk });
      onChanged();
    } catch (err) {
      setMsg({ error: errorText(err) });
    } finally {
      setCode('');
    }
  }

  async function regenerate(e: FormEvent) {
    e.preventDefault();
    setMsg({});
    try {
      setCodes((await mfaRegenerateCodes(password, code)).recovery_codes);
    } catch (err) {
      setMsg({ error: errorText(err) });
    } finally {
      setCode('');
      setPassword('');
    }
  }

  async function disable(e: FormEvent) {
    e.preventDefault();
    if (!(await askConfirm(t.mfa.confirmDisable, { danger: true }))) return;
    setMsg({});
    try {
      await mfaDisable(password, code);
      setCodes(null);
      setMsg({ ok: t.mfa.disabledOk });
      onChanged();
    } catch (err) {
      setMsg({ error: errorText(err) });
    } finally {
      setCode('');
      setPassword('');
    }
  }

  return (
    <section className="card">
      <h2>{t.mfa.title}</h2>
      <p className="muted small">{enabled ? t.mfa.statusOn : t.mfa.statusOff}</p>
      {codes && <RecoveryCodes codes={codes} onDone={() => setCodes(null)} />}

      {!enabled && !setup && (
        <form className="form" onSubmit={start}>
          <label>
            {t.settings.currentPassword}
            <input type="password" dir="ltr" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
          </label>
          <button type="submit" className="primary">{t.mfa.enable}</button>
        </form>
      )}

      {!enabled && setup && (
        <form className="form" onSubmit={confirm}>
          <p className="small">{t.mfa.scan}</p>
          <img src={setup.qr} alt={t.mfa.qrAlt} width={200} height={200} className="qr" />
          <p className="small">
            {t.mfa.manual} <code dir="ltr" className="mono">{setup.secret}</code>
          </p>
          <label>
            {t.mfa.codePlaceholder}
            <input dir="ltr" inputMode="numeric" autoComplete="one-time-code" maxLength={6} required value={code} onChange={(e) => setCode(e.target.value)} />
          </label>
          <button type="submit" className="primary">{t.mfa.confirm}</button>
        </form>
      )}

      {enabled && (
        <div className="stack tight">
          <form className="form" onSubmit={regenerate}>
            <h3>{t.mfa.newCodes}</h3>
            <label>
              {t.settings.currentPassword}
              <input type="password" dir="ltr" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
            </label>
            <label>
              {t.mfa.codePlaceholder}
              <input dir="ltr" inputMode="numeric" maxLength={6} required value={code} onChange={(e) => setCode(e.target.value)} />
            </label>
            <button type="submit" className="primary">{t.mfa.newCodesButton}</button>
          </form>
          <form className="form" onSubmit={disable}>
            <h3>{t.mfa.disable}</h3>
            <label>
              {t.settings.currentPassword}
              <input type="password" dir="ltr" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
            </label>
            <label>
              {t.mfa.codeOrRecovery}
              <input dir="ltr" maxLength={32} required value={code} onChange={(e) => setCode(e.target.value)} />
            </label>
            <button type="submit" className="link danger">{t.mfa.disable}</button>
          </form>
        </div>
      )}
      <Status {...msg} />
    </section>
  );
}
