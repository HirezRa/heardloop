import { useCallback, useEffect, useState } from 'react';
import { ApiError, checkAiConnection, type AiCheckResult, type Me } from './api';
import { installAiCheckDocUrl, installDocUrl } from './docsLinks';
import { LOCALE, t } from './i18n';
import { currentMembership } from './workspace';

function errorText(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 429) return t.aiCheck.tooMany;
    const known = (t.errors as Record<string, string>)[err.detail];
    if (known) return known;
  }
  return t.errors.generic;
}

function statusLabel(result: AiCheckResult): string {
  if (result.ok) return t.aiCheck.ok;
  const code = result.code ?? '';
  const map = t.aiCheck.codes as Record<string, string>;
  return map[code] ?? t.aiCheck.failed;
}

export default function AiSettings({ me }: { me: Me }) {
  const membership = currentMembership(me);
  const isOwner = membership?.role === 'owner';
  const [result, setResult] = useState<AiCheckResult | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const runCheck = useCallback(async () => {
    if (!membership) return;
    setBusy(true);
    setError('');
    try {
      setResult(await checkAiConnection(membership.workspace_id));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }, [membership]);

  useEffect(() => {
    if (!isOwner) return;
    void runCheck();
  }, [isOwner, runCheck]);

  if (!isOwner) return null;

  const setupUrl = installDocUrl('docs/INSTALL.md', 'docs/he/INSTALL.md', LOCALE) + '#13-optional-ai-writing-assistant';
  const checkDocUrl = installAiCheckDocUrl(LOCALE);

  return (
    <section className="card" style={{ marginTop: '1.25rem' }}>
      <h2>{t.aiCheck.title}</h2>
      <p className="muted">{t.aiCheck.hint}</p>
      {!me.ai_assist && (
        <p className="muted small">
          {t.aiCheck.notConfigured}{' '}
          <a href={setupUrl} target="_blank" rel="noreferrer noopener">
            {t.aiCheck.setupLink}
          </a>
        </p>
      )}
      {me.ai_assist && result && (
        <div className="stack">
          <p role="status">
            <strong className={result.ok ? 'ok' : 'error'}>{statusLabel(result)}</strong>
            {result.host && (
              <>
                {' · '}
                <bdi dir="ltr">{result.host}</bdi>
              </>
            )}
            {result.model && (
              <>
                {' · '}
                <bdi dir="ltr">{result.model}</bdi>
              </>
            )}
            {result.latency_ms != null && <> · {t.aiCheck.latency(result.latency_ms)}</>}
          </p>
          {!result.ok && result.detail && (
            <p className="muted small" dir="auto">
              {result.detail}
            </p>
          )}
        </div>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <div className="row gap" style={{ marginTop: '0.75rem' }}>
        <button type="button" className="secondary button" disabled={busy || !me.ai_assist} onClick={() => void runCheck()}>
          {busy ? t.aiCheck.checking : t.aiCheck.checkNow}
        </button>
        <a className="small" href={checkDocUrl} target="_blank" rel="noreferrer noopener">
          {t.aiCheck.docsLink}
        </a>
      </div>
    </section>
  );
}
