import { useEffect, useRef, useState, type FormEvent } from 'react';
import {
  ApiError,
  discardRestore,
  getRestoreStatus,
  inspectRestore,
  startRestore,
  uploadRestoreFile,
  type RestoreInspect,
  type RestoreStatus,
} from './api';
import { formatDateTime } from './dates';
import { t } from './i18n';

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

type Phase = 'idle' | 'uploading' | 'uploaded' | 'checking' | 'inspected' | 'running' | 'done' | 'failed';

const STEP_ORDER = ['maintenance', 'safety_copy', 'disconnect', 'database', 'media', 'rekey', 'migrate', 'finalize'];
const STATUS_POLL_MS = 2000;

/**
 * Instance owner only: restore the whole installation from a .hlbackup file.
 * upload -> check (file password) -> confirm with account password, two-step code and a typed word -> progress.
 * Progress polls a route that needs no session, because the restore ends every session.
 */
export default function RestoreCard() {
  const [phase, setPhase] = useState<Phase>('idle');
  const [file, setFile] = useState<File | null>(null);
  const [percent, setPercent] = useState(0);
  const [restoreId, setRestoreId] = useState<string | null>(null);
  const [password, setPassword] = useState('');
  const [inspect, setInspect] = useState<RestoreInspect | null>(null);
  const [error, setError] = useState('');
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [progress, setProgress] = useState<RestoreStatus | null>(null);
  const [lostContact, setLostContact] = useState(false);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => () => abortRef.current?.abort(), []);

  useEffect(() => {
    if (phase !== 'running' || !restoreId) return;
    let cancelled = false;
    const tick = async () => {
      try {
        const st = await getRestoreStatus(restoreId);
        if (cancelled) return;
        setLostContact(false);
        setProgress(st);
        if (st.status === 'done') setPhase('done');
        else if (st.status === 'failed') setPhase('failed');
      } catch {
        // The server may answer 503 or not at all for a moment around the swap: keep trying.
        if (!cancelled) setLostContact(true);
      }
    };
    const id = window.setInterval(() => void tick(), STATUS_POLL_MS);
    void tick();
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, [phase, restoreId]);

  function reset() {
    setPhase('idle');
    setFile(null);
    setPercent(0);
    setRestoreId(null);
    setPassword('');
    setInspect(null);
    setError('');
    setConfirmOpen(false);
    setProgress(null);
    setLostContact(false);
  }

  async function discardAndReset() {
    if (restoreId) await discardRestore(restoreId).catch(() => undefined);
    reset();
  }

  async function upload() {
    if (!file) return;
    setError('');
    setPercent(0);
    setPhase('uploading');
    abortRef.current = new AbortController();
    try {
      const res = await uploadRestoreFile(
        file,
        (loaded, total) => setPercent(total ? Math.min(100, Math.round((loaded / total) * 100)) : 0),
        abortRef.current.signal,
      );
      setRestoreId(res.id);
      setPhase('uploaded');
    } catch (err) {
      setPhase('idle');
      setError(errorText(err));
    }
  }

  async function check(e: FormEvent) {
    e.preventDefault();
    if (!restoreId) return;
    setError('');
    setPhase('checking');
    try {
      const res = await inspectRestore(restoreId, password);
      setInspect(res);
      if (res.verdict === 'ok') setPhase('inspected');
      else {
        setPhase('uploaded');
        if (res.verdict === 'too_new') setError(t.backup.restore.tooNew(res.required_version ?? ''));
        else if (res.verdict === 'bad_password') setError(t.backup.restore.badPassword);
        else setError(t.backup.restore.damaged);
      }
    } catch (err) {
      setPhase('uploaded');
      setError(errorText(err));
    }
  }

  async function confirmStart(accountPassword: string, code: string, word: string): Promise<string | null> {
    if (!restoreId) return null;
    try {
      await startRestore(restoreId, {
        password,
        current_password: accountPassword,
        mfa_code: code,
        confirm: word,
      });
    } catch (err) {
      return errorText(err);
    }
    setConfirmOpen(false);
    setProgress({ step: 'maintenance', status: 'running', error: null });
    setPhase('running');
    return null;
  }

  const r = t.backup.restore;
  const summary = inspect?.summary ?? null;
  const steps = r.steps as Record<string, string>;
  const reasons = r.reasons as Record<string, string>;
  const stepIndex = STEP_ORDER.indexOf(progress?.step ?? '');
  const rolledBack = progress?.error !== 'rollback_failed' && progress?.error !== 'interrupted';

  return (
    <div className="stack" style={{ marginTop: '1.25rem' }}>
      <h3>{r.title}</h3>
      <p className="muted">{r.hint}</p>

      {(phase === 'idle' || phase === 'uploading') && (
        <>
          <label>
            {r.chooseFile}
            <input
              type="file"
              accept=".hlbackup"
              disabled={phase === 'uploading'}
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            />
          </label>
          {phase === 'uploading' ? (
            <p role="status">
              {r.uploading(percent)} <progress max={100} value={percent} />
            </p>
          ) : (
            <button type="button" className="secondary button" disabled={!file} onClick={() => void upload()}>
              {r.upload}
            </button>
          )}
        </>
      )}

      {(phase === 'uploaded' || phase === 'checking') && (
        <form className="stack" onSubmit={(e) => void check(e)}>
          <label>
            {r.backupPassword}
            <input
              type="password"
              dir="ltr"
              autoComplete="off"
              required
              value={password}
              disabled={phase === 'checking'}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          <div className="row gap">
            <button type="submit" className="primary" disabled={phase === 'checking' || password.length < 1}>
              {r.check}
            </button>
            <button type="button" className="link" disabled={phase === 'checking'} onClick={() => void discardAndReset()}>
              {r.discard}
            </button>
          </div>
          {phase === 'checking' && <p role="status" className="muted">{r.checking}</p>}
        </form>
      )}

      {phase === 'inspected' && summary && inspect && (
        <div className="stack">
          <p>
            <strong>{r.summaryTitle}</strong>
          </p>
          <ul>
            <li>{r.createdAt(formatDateTime(new Date(summary.created_at)))}</li>
            <li>{r.version(summary.app_version)}</li>
            <li>
              {r.counts(
                summary.counts.workspaces,
                summary.counts.users,
                summary.counts.posts,
                summary.counts.media_files,
              )}
            </li>
            <li>{r.size(formatBytes(summary.db_bytes + summary.media_bytes))}</li>
          </ul>
          {inspect.key_differs && <p className="muted small">{r.keyDiffers}</p>}
          <div className="row gap">
            <button type="button" className="primary" onClick={() => setConfirmOpen(true)}>
              {r.restoreButton}
            </button>
            <button type="button" className="link" onClick={() => void discardAndReset()}>
              {r.discard}
            </button>
          </div>
        </div>
      )}

      {phase === 'running' && (
        <div className="stack" role="status" aria-live="polite">
          <p>
            <strong>{r.progressTitle}</strong>
          </p>
          <progress max={STEP_ORDER.length} value={Math.max(0, stepIndex)} />
          <p>{steps[progress?.step ?? ''] ?? ''}</p>
          <p className="muted small">{r.stillWorking}</p>
          {lostContact && <p className="muted small">{r.lostContact}</p>}
        </div>
      )}

      {phase === 'done' && (
        <div className="stack" role="status">
          <p className="ok">{r.doneTitle}</p>
          <p className="muted">{r.doneHint}</p>
          <button type="button" className="primary" onClick={() => window.location.assign('/')}>
            {r.signIn}
          </button>
        </div>
      )}

      {phase === 'failed' && (
        <div className="stack" role="alert">
          <p className="error">{r.failedTitle}</p>
          <p>{reasons[progress?.error ?? ''] ?? reasons.restore_failed}</p>
          <p className="muted">{rolledBack ? r.rolledBack : r.notRolledBack}</p>
          {rolledBack && (
            <button type="button" className="link" onClick={reset}>
              {r.close}
            </button>
          )}
        </div>
      )}

      {error && <p className="error" role="alert">{error}</p>}

      {confirmOpen && <RestoreConfirmDialog onCancel={() => setConfirmOpen(false)} onConfirm={confirmStart} />}
    </div>
  );
}

function RestoreConfirmDialog({
  onCancel,
  onConfirm,
}: {
  onCancel: () => void;
  onConfirm: (accountPassword: string, code: string, word: string) => Promise<string | null>;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const [password, setPassword] = useState('');
  const [code, setCode] = useState('');
  const [word, setWord] = useState('');
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const r = t.backup.restore;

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
    const failure = await onConfirm(password, code.trim(), word.trim());
    setSubmitting(false);
    if (failure) setError(failure);
  }

  return (
    <dialog ref={ref} className="modal" aria-label={r.dialogTitle} onClose={onCancel}>
      <form className="form" onSubmit={(e) => void submit(e)}>
        <h3>{r.dialogTitle}</h3>
        <p className="error">{r.dialogWarning}</p>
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
        <label>
          {r.confirmLabel(r.confirmWord)}
          <input autoComplete="off" required value={word} onChange={(e) => setWord(e.target.value)} />
        </label>
        {error && <p className="error" role="alert">{error}</p>}
        <div className="row-between">
          <button type="button" className="link" onClick={onCancel} disabled={submitting}>
            {t.settings.cancel}
          </button>
          <button
            type="submit"
            className="primary"
            disabled={submitting || password.length < 1 || code.trim().length < 6 || word.trim() !== r.confirmWord}
          >
            {r.confirmButton}
          </button>
        </div>
      </form>
    </dialog>
  );
}
