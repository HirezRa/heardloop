import { useId, useRef, useState } from 'react';
import {
  ApiError,
  importVoiceProfile,
  previewVoiceProfileImport,
  voiceProfileExportUrl,
  type ProfileFileKey,
  type ProfileImportFile,
  type ProfileImportMode,
  type VoiceProfile,
} from './api';
import { askConfirm } from './dialogs';
import { t } from './i18n';
import ShowMore from './ShowMore';

const NO_CHANGES: Record<ProfileFileKey, ProfileImportMode> = {
  voice: 'skip',
  audience: 'skip',
  story_bank: 'skip',
  rules: 'skip',
};

function errorText(err: unknown): string {
  const tr = t.settings.voiceProfile.transfer;
  if (err instanceof ApiError) {
    if (err.status === 403) return t.errors.forbidden;
    if (err.detail in tr.errors) return tr.errors[err.detail as keyof typeof tr.errors];
    if (err.status === 413) return tr.errors.profile_zip_too_large;
    if (err.status === 422) return tr.errors.profile_zip_invalid;
  }
  return t.errors.generic;
}

function FileDiff({ file }: { file: ProfileImportFile }) {
  const [open, setOpen] = useState(false);
  const listId = useId();
  const lines = file.diff.filter((d) => d.op !== 'same');
  const shown = open ? lines : lines.slice(0, 5);
  return (
    <>
      <ul id={listId} className="profile-diff">
        {shown.map((d, i) => (
          <li key={i} className={d.op === 'add' ? 'diff-add' : 'diff-remove'}>
            <span className="diff-sign" aria-hidden="true">
              {d.op === 'add' ? '+' : '−'}
            </span>
            <span className="visually-hidden">
              {d.op === 'add' ? t.settings.voiceProfile.transfer.added : t.settings.voiceProfile.transfer.removed}
            </span>
            <bdi dir="auto">{d.text || ' '}</bdi>
          </li>
        ))}
      </ul>
      <ShowMore total={lines.length} expanded={open} onToggle={() => setOpen(!open)} controls={listId} />
    </>
  );
}

export default function VoiceProfileTransfer({
  workspaceId,
  canEdit,
  onImported,
}: {
  workspaceId: string;
  canEdit: boolean;
  onImported: (p: VoiceProfile) => void;
}) {
  const fileRef = useRef<HTMLInputElement>(null);
  const inputId = useId();
  const [file, setFile] = useState<File | null>(null);
  const [files, setFiles] = useState<ProfileImportFile[] | null>(null);
  const [modes, setModes] = useState<Record<ProfileFileKey, ProfileImportMode>>(NO_CHANGES);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok?: string; error?: string }>({});
  const tr = t.settings.voiceProfile.transfer;

  function reset() {
    setFile(null);
    setFiles(null);
    setModes(NO_CHANGES);
    if (fileRef.current) fileRef.current.value = '';
  }

  async function onFile(chosen: File | null) {
    setMsg({});
    if (!chosen) {
      reset();
      return;
    }
    setBusy(true);
    try {
      const res = await previewVoiceProfileImport(workspaceId, chosen);
      const next = { ...NO_CHANGES };
      for (const f of res.files) if (f.present && f.changed) next[f.key] = 'merge';
      setFile(chosen);
      setFiles(res.files);
      setModes(next);
    } catch (err) {
      reset();
      setMsg({ error: errorText(err) });
    } finally {
      setBusy(false);
    }
  }

  async function onApply() {
    if (!file || !files) return;
    if (Object.values(modes).includes('replace') && !(await askConfirm(tr.replaceConfirm, { danger: true }))) return;
    setBusy(true);
    setMsg({});
    try {
      const saved = await importVoiceProfile(workspaceId, file, modes);
      onImported(saved);
      reset();
      setMsg({ ok: tr.imported });
    } catch (err) {
      setMsg({ error: errorText(err) });
    } finally {
      setBusy(false);
    }
  }

  const nothingChosen = Object.values(modes).every((m) => m === 'skip');

  return (
    <section className="card stack" aria-labelledby={`${inputId}-title`}>
      <h3 id={`${inputId}-title`}>{tr.title}</h3>
      <p className="muted">{tr.hint}</p>
      <p className="muted small">
        <bdi dir="ltr">voice.md · audience.md · story-bank.md · rules.md · AGENTS.md</bdi>
      </p>
      <div className="row gap wrap">
        <a className="profile-export" href={voiceProfileExportUrl(workspaceId)} download>
          {tr.export}
        </a>
      </div>
      {canEdit && (
        <div className="stack profile-import-pick">
          <span id={`${inputId}-label`}>{tr.importLabel}</span>
          <span id={`${inputId}-hint`} className="muted small">
            {tr.importHint}
          </span>
          <div className="row gap wrap">
            <button
              type="button"
              disabled={busy}
              style={{ minHeight: 44 }}
              aria-describedby={`${inputId}-label ${inputId}-hint`}
              onClick={() => fileRef.current?.click()}
            >
              {tr.chooseFile}
            </button>
            {file && <bdi dir="auto">{file.name}</bdi>}
          </div>
          <input
            ref={fileRef}
            id={inputId}
            type="file"
            accept=".zip,application/zip"
            hidden
            onChange={(e) => void onFile(e.target.files?.[0] ?? null)}
          />
        </div>
      )}
      {msg.error && (
        <p className="error" role="alert">
          {msg.error}
        </p>
      )}
      {msg.ok && (
        <p className="ok" role="status">
          {msg.ok}
        </p>
      )}
      {files && (
        <div className="stack">
          <h4>{tr.previewTitle}</h4>
          <p className="muted small">{tr.privateNotesKept}</p>
          {files.map((f) => (
            <fieldset key={f.key} className="profile-import-file" disabled={busy || !f.present}>
              <legend>
                <bdi dir="ltr">{f.name}</bdi>
                {' — '}
                {!f.present ? tr.notInZip : f.changed ? tr.changed : tr.unchanged}
              </legend>
              {f.present && f.changed && <FileDiff file={f} />}
              {f.present && (
                <div className="row gap wrap" role="radiogroup" aria-label={tr.modeLabel(f.name)}>
                  {(['skip', 'merge', 'replace'] as const).map((m) => (
                    <label key={m} className="profile-mode">
                      <input
                        type="radio"
                        name={`${inputId}-${f.key}`}
                        value={m}
                        checked={modes[f.key] === m}
                        onChange={() => setModes({ ...modes, [f.key]: m })}
                      />
                      <span>{tr.modes[m]}</span>
                    </label>
                  ))}
                </div>
              )}
            </fieldset>
          ))}
          <p className="muted small">{tr.agentsNote}</p>
          <div className="actions">
            <button
              type="button"
              className="primary"
              disabled={busy || nothingChosen}
              style={{ minHeight: 44 }}
              onClick={() => void onApply()}
            >
              {tr.apply}
            </button>
            <button type="button" disabled={busy} style={{ minHeight: 44 }} onClick={reset}>
              {t.ux.cancel}
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
