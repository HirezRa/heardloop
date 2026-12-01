// In-app replacements for window.confirm / window.prompt: a native <dialog> opened with showModal() (focus moves
// in and stays, Escape cancels), themed and right-to-left like the rest of the app, with a multi-line field where
// a comment is asked for and an error next to the field instead of a silent cancel on empty input.
// Built with DOM calls so non-React code (nav.ts) can await it too. Text goes in via textContent only.
import { t } from './i18n';

type AskOptions = {
  /** Text of the confirming button (default: OK). */
  confirmLabel?: string;
  /** A destructive action: red confirming button, focus starts on Cancel. */
  danger?: boolean;
};

type FieldOptions = AskOptions & {
  /** A textarea instead of a one-line input (comments). */
  multiline?: boolean;
  /** An empty answer shows an error instead of closing. Default true. */
  required?: boolean;
  inputType?: 'text' | 'url';
};

let seq = 0;

function show(message: string, opts: FieldOptions & { field: boolean }): Promise<string | null> {
  return new Promise((resolve) => {
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const id = `ask-${++seq}`;

    const dialog = document.createElement('dialog');
    dialog.className = 'notes-dialog ask-dialog';
    dialog.setAttribute('aria-labelledby', `${id}-msg`);
    if (!opts.field) dialog.setAttribute('role', 'alertdialog');

    const form = document.createElement('form');
    form.method = 'dialog';
    form.noValidate = true;

    const text = document.createElement('p');
    text.id = `${id}-msg`;
    text.className = 'ask-message';
    text.textContent = message;
    form.append(text);

    let field: HTMLInputElement | HTMLTextAreaElement | null = null;
    const error = document.createElement('p');
    error.id = `${id}-err`;
    error.className = 'error';
    error.hidden = true;
    if (opts.field) {
      if (opts.multiline) {
        const area = document.createElement('textarea');
        area.rows = 3;
        field = area;
      } else {
        const input = document.createElement('input');
        input.type = opts.inputType ?? 'text';
        field = input;
      }
      field.dir = 'auto';
      field.setAttribute('aria-labelledby', `${id}-msg`);
      field.setAttribute('aria-describedby', error.id);
      form.append(field);
    }
    form.append(error);

    const actions = document.createElement('div');
    actions.className = 'actions';
    const ok = document.createElement('button');
    ok.type = 'submit';
    ok.value = 'ok';
    ok.className = opts.danger ? 'danger-btn' : 'primary';
    ok.textContent = opts.confirmLabel ?? t.ux.ok;
    const cancel = document.createElement('button');
    cancel.type = 'button';
    cancel.textContent = t.ux.cancel;
    cancel.addEventListener('click', () => dialog.close(''));
    actions.append(ok, cancel);
    form.append(actions);
    dialog.append(form);

    form.addEventListener('submit', (e) => {
      if (field && opts.required !== false && !field.value.trim()) {
        e.preventDefault();
        error.textContent = t.ux.required;
        error.hidden = false;
        error.setAttribute('role', 'alert');
        field.setAttribute('aria-invalid', 'true');
        field.focus();
      }
    });
    dialog.addEventListener('close', () => {
      const accepted = dialog.returnValue === 'ok';
      resolve(accepted ? (field ? field.value.trim() : '') : null);
      dialog.remove();
      opener?.focus();
    });

    document.body.append(dialog);
    dialog.returnValue = '';
    dialog.showModal();
    (field ?? (opts.danger ? cancel : ok)).focus();
  });
}

/** Yes / no question. Resolves true only when the user confirms. */
export function askConfirm(message: string, opts: AskOptions = {}): Promise<boolean> {
  return show(message, { ...opts, field: false }).then((v) => v !== null);
}

/** Asks for a short text (or a comment with `multiline`). Resolves the trimmed text, or null when cancelled. */
export function askText(message: string, opts: FieldOptions = {}): Promise<string | null> {
  return show(message, { ...opts, field: true });
}
