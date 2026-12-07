import { useEffect, useId, useRef, useState } from 'react';
import { parseTime } from './dates';
import { t } from './i18n';
import Icon from './Icon';
import { COMMON_TIMES, addMinutes, formatHhMm, parseHhMm, snapMinute } from './timePickerMath';

export { COMMON_TIMES };

const HOURS = Array.from({ length: 24 }, (_, i) => i);
const MINUTES = Array.from({ length: 12 }, (_, i) => i * 5);

/**
 * 24h time text field with clock popover. Typing wins while focused; ArrowUp/Down adjust by 5 minutes.
 * value / onChange are "HH:mm" (24h).
 */
export function TimePicker({
  value,
  onChange,
  disabled,
  zoneLabel,
  quickPicks = [...COMMON_TIMES],
}: {
  value: string;
  onChange: (hhmm: string) => void;
  disabled?: boolean;
  /** Time zone shown under the popover (audience or workspace). */
  zoneLabel?: string;
  quickPicks?: string[];
}) {
  const popId = useId();
  const rootRef = useRef<HTMLSpanElement>(null);
  const [open, setOpen] = useState(false);
  const [text, setText] = useState(value || '09:00');
  const [bad, setBad] = useState(false);
  const { h: hour, m: minute } = parseHhMm(value || '09:00');
  const minuteSnap = snapMinute(minute);

  useEffect(() => {
    setText(value || '09:00');
    setBad(false);
  }, [value]);

  useEffect(() => {
    if (!open) return;
    function onDoc(e: MouseEvent) {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false);
    }
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape') setOpen(false);
    }
    document.addEventListener('mousedown', onDoc);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDoc);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  function commit(raw: string) {
    const parsed = parseTime(raw);
    setBad(!parsed);
    if (parsed) onChange(parsed);
  }

  function pick(h: number, m: number) {
    onChange(formatHhMm(h, m));
    setOpen(false);
  }

  const picks = [...new Set(quickPicks.filter((x) => /^\d{2}:\d{2}$/.test(x)))].slice(0, 12);

  return (
    <span className="time-picker" ref={rootRef}>
      <input
        type="text"
        dir="ltr"
        inputMode="numeric"
        placeholder="HH:mm"
        className={bad ? 'time invalid' : 'time'}
        aria-label={t.dates.time}
        aria-invalid={bad || undefined}
        aria-expanded={open}
        aria-controls={open ? popId : undefined}
        value={text}
        disabled={disabled}
        onChange={(e) => setText(e.target.value)}
        onBlur={(e) => commit(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
            e.preventDefault();
            const base = parseTime(text) ?? value ?? '09:00';
            const next = addMinutes(base, e.key === 'ArrowUp' ? 5 : -5);
            setText(next);
            setBad(false);
            onChange(next);
          } else if (e.key === 'Enter') {
            e.preventDefault();
            commit(text);
          }
        }}
      />
      <button
        type="button"
        className="pick"
        disabled={disabled}
        aria-label={t.dates.pickTime}
        aria-expanded={open}
        aria-controls={open ? popId : undefined}
        onClick={() => setOpen((o) => !o)}
      >
        <Icon name="clock" size={16} />
      </button>
      {open && (
        <div className="time-popover" id={popId} role="dialog" aria-label={t.dates.pickTime}>
          <div className="time-popover-section">
            <div className="time-popover-label">{t.dates.hours}</div>
            <div className="time-hour-grid" dir="ltr">
              {HOURS.map((h) => (
                <button
                  key={h}
                  type="button"
                  className={h === hour ? 'active' : undefined}
                  onClick={() => pick(h, minuteSnap)}
                >
                  {formatHhMm(h, 0).slice(0, 2)}
                </button>
              ))}
            </div>
          </div>
          <div className="time-popover-section">
            <div className="time-popover-label">{t.dates.minutes}</div>
            <div className="time-min-grid" dir="ltr">
              {MINUTES.map((m) => (
                <button
                  key={m}
                  type="button"
                  className={m === minuteSnap ? 'active' : undefined}
                  onClick={() => pick(hour, m)}
                >
                  {formatHhMm(0, m).slice(3)}
                </button>
              ))}
            </div>
          </div>
          {picks.length > 0 && (
            <div className="time-popover-section">
              <div className="time-popover-label">{t.dates.quickPicks}</div>
              <div className="time-quick" dir="ltr">
                {picks.map((p) => (
                  <button key={p} type="button" onClick={() => { onChange(p); setOpen(false); }}>
                    {p}
                  </button>
                ))}
              </div>
            </div>
          )}
          {zoneLabel && (
            <p className="muted small time-zone-label">
              {t.dates.timeZone(zoneLabel)}
            </p>
          )}
        </div>
      )}
    </span>
  );
}
