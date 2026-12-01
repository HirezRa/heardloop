// One way to clear lists everywhere (activity log, notifications, webhook deliveries), modelled on the activity
// log: a "Clear…" panel with "Older than a date" / "Everything" (and a password where the server asks for one),
// plus, for lists you can pick from, row checkboxes with a bar for the picked rows. Every clear asks first.
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { DateInput } from './DateInputs';
import { askConfirm } from './dialogs';
import { t } from './i18n';
import Icon from './Icon';

/** Start of a local calendar day as an ISO instant with offset (what the clear endpoints expect). */
export function startOfDay(day: string): string {
  const [y, m, d] = day.split('-').map(Number);
  return new Date(y, m - 1, d).toISOString();
}

/** Picked row ids. Ids that are no longer listed (cleared, reloaded) drop out via `keep`. */
export function useSelection<K extends string | number>() {
  const [picked, setPicked] = useState<Set<K>>(new Set());
  return {
    picked,
    size: picked.size,
    has: (k: K) => picked.has(k),
    toggle: (k: K) =>
      setPicked((cur) => {
        const next = new Set(cur);
        if (next.has(k)) next.delete(k);
        else next.add(k);
        return next;
      }),
    setMany: (keys: K[], on: boolean) =>
      setPicked((cur) => {
        const next = new Set(cur);
        for (const k of keys) {
          if (on) next.add(k);
          else next.delete(k);
        }
        return next;
      }),
    clear: () => setPicked(new Set()),
    keep: (keys: K[]) => setPicked((cur) => new Set([...cur].filter((k) => keys.includes(k)))),
  };
}

/** "Select all shown" checkbox; shows the mixed state when only some rows are picked. */
export function SelectAll<K extends string | number>({
  keys,
  selection,
}: {
  keys: K[];
  selection: ReturnType<typeof useSelection<K>>;
}) {
  const ref = useRef<HTMLInputElement>(null);
  const count = keys.filter((k) => selection.has(k)).length;
  const all = keys.length > 0 && count === keys.length;
  useEffect(() => {
    if (ref.current) ref.current.indeterminate = count > 0 && !all;
  }, [count, all]);
  if (keys.length === 0) return null;
  return (
    <label className="check small select-all">
      <input ref={ref} type="checkbox" checked={all} onChange={() => selection.setMany(keys, !all)} />
      {t.clear.selectAll}
    </label>
  );
}

/** The row above a pickable list: "select all shown" and, while rows are picked, the selection bar. */
export function ListTools({ children, show }: { children: ReactNode; show: boolean }) {
  if (!show) return null;
  return <div className="list-tools">{children}</div>;
}

/** Shown while rows are picked: how many, clear them, or drop the selection. */
export function SelectionBar({
  count,
  confirmText,
  onClear,
  onCancel,
}: {
  count: number;
  confirmText: (n: number) => string;
  onClear: () => Promise<void>;
  onCancel: () => void;
}) {
  const [busy, setBusy] = useState(false);
  if (count === 0) return null;
  return (
    <div className="selection-bar" role="region" aria-label={t.clear.selectionLabel}>
      <span aria-live="polite">{t.clear.selected(count)}</span>
      <button
        type="button"
        className="danger-btn"
        disabled={busy}
        onClick={async () => {
          if (!(await askConfirm(confirmText(count), { confirmLabel: t.clear.clearSelected, danger: true }))) return;
          setBusy(true);
          try {
            await onClear();
          } finally {
            setBusy(false);
          }
        }}
      >
        {t.clear.clearSelected}
      </button>
      <button type="button" className="link" onClick={onCancel}>
        {t.clear.cancelSelection}
      </button>
    </div>
  );
}

type Mode = 'before' | 'all';

/**
 * The "Clear…" link and its panel. `onClear` gets the mode, the cut-off instant (for "before") and the password
 * (only when `needsPassword`), and returns how many rows went; errors it throws are shown in the panel.
 */
export function ClearPanel({
  hint,
  confirmAll,
  confirmBefore,
  done,
  needsPassword = false,
  onClear,
  errorText,
}: {
  hint: string;
  confirmAll: string;
  confirmBefore: string;
  done: (n: number) => string;
  needsPassword?: boolean;
  onClear: (mode: Mode, before: string | null, password: string) => Promise<number>;
  errorText: (e: unknown) => string;
}) {
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState<Mode>('before');
  const [day, setDay] = useState<string | null>(null);
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok?: string; error?: string }>({});

  async function run() {
    if (mode === 'before' && !day) return setMsg({ error: t.clear.pickDate });
    if (!(await askConfirm(mode === 'all' ? confirmAll : confirmBefore, { confirmLabel: t.clear.delete, danger: true })))
      return;
    setBusy(true);
    try {
      const n = await onClear(mode, mode === 'before' && day ? startOfDay(day) : null, password);
      setMsg({ ok: done(n) });
      setPassword('');
      setOpen(false);
    } catch (e) {
      setMsg({ error: errorText(e) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="clear-panel">
      <button type="button" className="clear-open" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        <Icon name="trash" size={16} />
        {t.clear.open}
      </button>
      {open && (
        <div className="purge-box" role="region" aria-label={t.clear.open}>
          <p className="small">{hint}</p>
          <div className="choices" role="radiogroup" aria-label={t.clear.open}>
            {(['before', 'all'] as Mode[]).map((m) => (
              <button
                key={m}
                type="button"
                role="radio"
                aria-checked={mode === m}
                className={mode === m ? 'choice active' : 'choice'}
                onClick={() => setMode(m)}
              >
                {m === 'before' ? t.clear.before : t.clear.all}
              </button>
            ))}
          </div>
          <div className="clear-fields">
            {mode === 'before' && (
              <div className="field">
                <span>{t.clear.beforeDate}</span>
                <DateInput value={day} onChange={setDay} label={t.clear.beforeDate} />
              </div>
            )}
            {needsPassword && (
              <label className="field">
                {t.settings.currentPassword}
                <input
                  type="password"
                  autoComplete="current-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
              </label>
            )}
            <div className="clear-actions">
              <button
                type="button"
                className="danger-btn"
                disabled={busy || (needsPassword && !password)}
                onClick={() => void run()}
              >
                {t.clear.delete}
              </button>
              <button type="button" onClick={() => setOpen(false)}>
                {t.clear.cancel}
              </button>
            </div>
          </div>
          {msg.error && (
            <p className="error" role="alert">
              {msg.error}
            </p>
          )}
        </div>
      )}
      {!open && msg.ok && (
        <p className="ok" role="status">
          {msg.ok}
        </p>
      )}
    </div>
  );
}
