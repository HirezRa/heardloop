import { useEffect, useRef, useState } from 'react';
import { datePlaceholder, dayToText, parseDay } from './dates';
import { t } from './i18n';
import Icon from './Icon';
import { COMMON_TIMES, TimePicker } from './TimePicker';

// Native date inputs show the browser's format, not the user's preference, so we show a text field in the
// chosen format (Settings -> Appearance) and keep the native picker behind a button.

type PickerInput = HTMLInputElement & { showPicker?: () => void };

function openPicker(el: PickerInput | null) {
  if (!el) return;
  try {
    el.showPicker?.();
  } catch {
    el.focus();
  }
}

/** value / onChange: "yyyy-mm-dd" or null. */
export function DateInput({
  value,
  onChange,
  disabled,
  min,
  label,
}: {
  value: string | null;
  onChange: (v: string | null) => void;
  disabled?: boolean;
  min?: string;
  label?: string;
}) {
  const native = useRef<PickerInput>(null);
  const [text, setText] = useState(dayToText(value));
  const [bad, setBad] = useState(false);
  useEffect(() => {
    setText(dayToText(value));
    setBad(false);
  }, [value]);


  function commit(raw: string) {
    if (!raw.trim()) {
      setBad(false);
      return onChange(null);
    }
    const parsed = parseDay(raw);
    setBad(!parsed);
    if (parsed) onChange(parsed);
  }

  return (
    <span className="date-field">
      <input
        type="text"
        dir="ltr"
        inputMode="numeric"
        placeholder={datePlaceholder()}
        aria-label={label}
        aria-invalid={bad || undefined}
        title={bad ? t.dates.invalidDate : undefined}
        className={bad ? 'invalid' : undefined}
        value={text}
        disabled={disabled}
        onChange={(e) => setText(e.target.value)}
        onBlur={(e) => commit(e.target.value)}
      />
      <button type="button" className="pick" disabled={disabled} aria-label={t.dates.pick} onClick={() => openPicker(native.current)}>
        <Icon name="calendar" size={16} />
      </button>
      <input
        ref={native}
        type="date"
        tabIndex={-1}
        aria-hidden="true"
        className="native-hidden"
        value={value ?? ''}
        min={min}
        onChange={(e) => onChange(e.target.value || null)}
      />
    </span>
  );
}

/** value / onChange: "yyyy-mm-ddTHH:mm" (wall-clock, workspace zone). Schedule fields: always 24h (#117). */
export function DateTimeInput({
  value,
  onChange,
  disabled,
  label,
  zoneLabel,
  quickPicks,
}: {
  value: string;
  onChange: (v: string) => void;
  disabled?: boolean;
  label?: string;
  /** Audience or workspace time zone shown in the clock popover. */
  zoneLabel?: string;
  quickPicks?: string[];
}) {
  const day = value.slice(0, 10) || null;
  const hhmm = value.slice(11, 16) || '09:00';
  return (
    <span className="datetime-field">
      <DateInput
        value={day}
        label={label}
        disabled={disabled}
        onChange={(d) => d && onChange(`${d}T${hhmm}`)}
      />
      <TimePicker
        value={hhmm}
        disabled={disabled}
        zoneLabel={zoneLabel}
        quickPicks={quickPicks ?? [...COMMON_TIMES]}
        onChange={(t) => day && onChange(`${day}T${t}`)}
      />
    </span>
  );
}
