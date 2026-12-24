import { useId, useState } from 'react';
import { ApiError, hookLibrary, suggestHooks, type Hook, type HookSuggestion } from './api';
import { ratePercent, replaceOpening } from './hookText';
import { t } from './i18n';

function errorText(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 429) return t.ai.tooMany;
    if (err.detail === 'ai_not_configured') return t.ai.notConfigured;
    if (err.detail.startsWith('ai_failed:')) {
      const code = err.detail.slice('ai_failed:'.length);
      return (t.ai.codes as Record<string, string>)[code] ?? t.ai.failed;
    }
  }
  return t.errors.generic;
}

function HookResult({ hook }: { hook: Hook }) {
  const rate = ratePercent(hook.engagement_rate);
  return (
    <span className="muted small">
      {rate && hook.impressions !== null ? t.hooks.result(hook.impressions.toLocaleString(), rate) : t.hooks.noNumbers}
    </span>
  );
}

function HookCard({ hook }: { hook: Hook }) {
  return (
    <div className="hook-card">
      <p className="hook-text" dir="auto">
        <bdi>{hook.hook}</bdi>
      </p>
      <div className="hook-meta">
        <HookResult hook={hook} />
        {hook.traits.map((tr) => (
          <span key={tr} className="hook-trait">
            {t.hooks.traits[tr]}
          </span>
        ))}
      </div>
    </div>
  );
}

/**
 * Hook library (#85): openings of published posts with their numbers (read-only, no AI), and with AI a
 * "3 hooks" action whose suggestions each show the closest past opening and its result.
 */
export default function HookIdeas({
  workspaceId,
  body,
  aiOn,
  canWrite,
  disabled,
  onChange,
}: {
  workspaceId: string;
  body: string;
  aiOn: boolean;
  canWrite: boolean;
  disabled?: boolean;
  onChange: (body: string) => void;
}) {
  const titleId = useId();
  const [open, setOpen] = useState(false);
  const [library, setLibrary] = useState<{ hooks: Hook[]; total: number; measured: number } | null>(null);
  const [suggestions, setSuggestions] = useState<HookSuggestion[] | null>(null);
  const [busy, setBusy] = useState<'loading' | 'suggesting' | null>(null);
  const [error, setError] = useState('');
  const [note, setNote] = useState('');

  async function show() {
    setOpen(true);
    setError('');
    setNote('');
    if (library) return;
    setBusy('loading');
    try {
      setLibrary(await hookLibrary(workspaceId, 5));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(null);
    }
  }

  async function suggest() {
    setError('');
    setNote('');
    if (!body.trim()) {
      setError(t.ai.nothingToWorkOn);
      return;
    }
    setBusy('suggesting');
    try {
      const res = await suggestHooks(workspaceId, body);
      if (!res.suggestions.length) setError(t.ai.codes.empty);
      setSuggestions(res.suggestions);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(null);
    }
  }

  function use(s: HookSuggestion) {
    onChange(replaceOpening(body, s.text));
    setNote(t.hooks.used);
  }

  function close() {
    setOpen(false);
    setSuggestions(null);
    setError('');
    setNote('');
  }

  if (!open) {
    return (
      <button type="button" className="hook-ideas-btn" disabled={disabled} onClick={() => void show()}>
        {t.hooks.button}
      </button>
    );
  }

  const locked = disabled || busy !== null;
  return (
    <div className="hook-ideas" role="group" aria-labelledby={titleId}>
      <h3 id={titleId} className="hook-ideas-title">
        {t.hooks.title}
      </h3>
      <p className="muted small">{t.hooks.hint}</p>
      {busy === 'loading' && (
        <p className="muted small" role="status">
          {t.hooks.loading}
        </p>
      )}
      {library && library.hooks.length === 0 && <p className="muted small">{t.hooks.empty}</p>}
      {library && library.hooks.length > 0 && (
        <>
          <p className="muted small">{t.hooks.measuredOf(library.measured, library.total)}</p>
          <ul className="hook-list">
            {library.hooks.map((h) => (
              <li key={h.post_id}>
                <HookCard hook={h} />
              </li>
            ))}
          </ul>
        </>
      )}

      {canWrite && aiOn && (
        <div className="hook-suggest">
          <p className="muted small">{t.hooks.suggestHint}</p>
          <div className="actions">
            <button type="button" className="primary" disabled={locked} onClick={() => void suggest()}>
              {busy === 'suggesting' ? t.hooks.suggesting : t.hooks.suggest}
            </button>
          </div>
          {suggestions && suggestions.length > 0 && (
            <ol className="hook-suggestions" aria-live="polite">
              {suggestions.map((s, i) => (
                <li key={`${i}-${s.text}`} className="hook-suggestion">
                  <p className="hook-text" dir="auto">
                    <bdi>{s.text}</bdi>
                  </p>
                  {s.foreign_words.length > 0 && (
                    <p className="ai-warn small">{t.ai.foreignScript(s.foreign_words.join(', '))}</p>
                  )}
                  <div className="hook-similar">
                    {s.similar ? (
                      <>
                        <span className="muted small">{t.hooks.similar}</span>
                        <HookCard hook={s.similar} />
                      </>
                    ) : (
                      <span className="muted small">{t.hooks.noSimilar}</span>
                    )}
                  </div>
                  <div className="actions">
                    <button type="button" disabled={locked} onClick={() => use(s)} title={t.hooks.useHint}>
                      {t.hooks.use}
                    </button>
                  </div>
                </li>
              ))}
            </ol>
          )}
        </div>
      )}
      {canWrite && !aiOn && <p className="muted small">{t.hooks.noAi}</p>}

      <div className="actions">
        <button type="button" className="link" disabled={busy === 'suggesting'} onClick={close}>
          {t.posts.close}
        </button>
      </div>
      {note && (
        <p className="ok small" role="status">
          {note}
        </p>
      )}
      {error && (
        <p className="error small" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
