import { useEffect, useRef, useState, type FormEvent } from 'react';
import {
  ApiError,
  getRestoreStatus,
  startNightlyRestore,
  type NightlyBackupSet,
  type RestoreStatus,
} from './api';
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
    if (err.detail === 'bad_passphrase') return t.backup.nightlyBadPassphrase;
    if (err.detail === 'passphrase_required') return t.backup.nightlyPassphraseRequired;
    if (err.detail === 'damaged') return t.backup.restore.damaged;
    if (err.status === 422) return t.errors.invalid;
  }
  return t.errors.generic;
}

const STEP_ORDER = ['maintenance', 'safety_copy', 'disconnect', 'database', 'media', 'rekey', 'migrate', 'finalize'];
const STATUS_POLL_MS = 2000;

type Phase = 'idle' | 'confirm' | 'running' | 'done' | 'failed';

export default function NightlyRestoreRow({ set }: { set: NightlyBackupSet }) {
  const [phase, setPhase] = useState<Phase>('idle');
  const [restoreId, setRestoreId] = useState<string | null>(null);
  const [progress, setProgress] = useState<RestoreStatus | null>(null);
  const [lostContact, setLostContact] = useState(false);
  const [error, setError] = useState('');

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

  if (set.status !== 'ok') {
    return null;
  }

  const r = t.backup.restore;
  const steps = r.steps as Record<string, string>;
  const reasons = r.reasons as Record<string, string>;
  const stepIndex = STEP_ORDER.indexOf(progress?.step ?? '');
  const rolledBack = progress?.error !== 'rollback_failed' && progress?.error !== 'interrupted';

  async function onConfirm(
    accountPassword: string,
    code: string,
    word: string,
    passphrase: string,
  ): Promise<string | null> {
    try {
      const res = await startNightlyRestore(set.set_name, {
        current_password: accountPassword,
        mfa_code: code,
        confirm: word,
        ...(set.encrypted ? { passphrase } : {}),
      });
      setRestoreId(res.id);
      setProgress({ step: 'maintenance', status: 'running', error: null });
      setPhase('running');
      setError('');
      return null;
    } catch (err) {
      return errorText(err);
    }
  }

  return (
    <div className="stack" style={{ marginTop: '0.35rem' }}>
      {phase === 'idle' && (
        <button type="button" className="secondary button" onClick={() => setPhase('confirm')}>
          {t.backup.nightlyRestore}
        </button>
      )}
      {phase === 'confirm' && (
        <NightlyConfirmDialog
          encrypted={set.encrypted}
          onCancel={() => setPhase('idle')}
          onConfirm={onConfirm}
        />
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
            <button type="button" className="link" onClick={() => setPhase('idle')}>
              {r.close}
            </button>
          )}
        </div>
      )}
      {error && <p className="error" role="alert">{error}</p>}
    </div>
  );
}

function NightlyConfirmDialog({
  encrypted,
  onCancel,
  onConfirm,
}: {
  encrypted: boolean;
  onCancel: () => void;
  onConfirm: (
    accountPassword: string,
    code: string,
    word: string,
    passphrase: string,
  ) => Promise<string | null>;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const [password, setPassword] = useState('');
  const [code, setCode] = useState('');
  const [word, setWord] = useState('');
  const [passphrase, setPassphrase] = useState('');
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
    const failure = await onConfirm(password, code.trim(), word.trim(), passphrase);
    setSubmitting(false);
    if (failure) setError(failure);
  }

  const passphraseOk = !encrypted || passphrase.length > 0;

  return (
    <dialog ref={ref} className="modal" aria-label={r.dialogTitle} onClose={onCancel}>
      <form className="form" onSubmit={(e) => void submit(e)}>
        <h3>{r.dialogTitle}</h3>
        <p className="error">{r.dialogWarning}</p>
        {encrypted && (
          <label>
            {t.backup.nightlyPassphrase}
            <input
              type="password"
              dir="ltr"
              autoComplete="off"
              required
              value={passphrase}
              onChange={(e) => setPassphrase(e.target.value)}
            />
          </label>
        )}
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
            disabled={
              submitting ||
              !passphraseOk ||
              password.length < 1 ||
              code.trim().length < 6 ||
              word.trim() !== r.confirmWord
            }
          >
            {r.confirmButton}
          </button>
        </div>
      </form>
    </dialog>
  );
}
