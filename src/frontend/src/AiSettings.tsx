import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ApiError,
  checkAiConnection,
  checkAiForm,
  fetchMe,
  getAiSettings,
  listAiModels,
  normalizeAiUrl,
  removeAiKey,
  resetAiSettings,
  saveAiSettings,
  type AiCheckResult,
  type AiFormBody,
  type AiModelOption,
  type AiProvider,
  type AiSettingsView,
  type Me,
} from './api';
import { mapAiFormError } from './aiErrors';
import { clearModelsListCache, listAiModelsCached } from './aiModelListCache';
import { afterModelRefresh, filterModels } from './aiModelPicker';
import { installAiCheckDocUrl, installDocUrl } from './docsLinks';
import { LOCALE, t } from './i18n';
import { currentMembership } from './workspace';

type Mode = 'local' | 'cloud';
type StepUpKind = 'save' | 'reset' | 'remove-key' | null;

const CLOUD_PROVIDERS: AiProvider[] = ['openrouter', 'openai', 'anthropic', 'other'];
const KEY_LINKS: Record<string, string> = {
  openrouter: 'https://openrouter.ai/keys',
  openai: 'https://platform.openai.com/api-keys',
  anthropic: 'https://console.anthropic.com/settings/keys',
};
const MODEL_OTHER = '__other__';
/** Show a filter box once the list is long enough that scrolling alone is awkward. */
const MODEL_FILTER_THRESHOLD = 10;

function errorText(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.detail === 'instance_owner_required' && Array.isArray(err.info?.workspaces)) {
      const names = (err.info.workspaces as string[]).join(', ');
      return `${t.errors.instance_owner_required} (${names})`;
    }
    return mapAiFormError(
      { status: err.status, detail: err.detail },
      {
        slowUpstream: t.aiCheck.slowUpstream,
        chooseModel: t.aiSetup.errors.ai_model_required,
        unreachable: t.aiCheck.codes.unreachable,
        tooMany: t.aiCheck.tooMany,
        generic: t.errors.generic,
        byDetail: {
          ...(t.errors as Record<string, string>),
          ...(t.aiSetup.errors as Record<string, string>),
          ...(t.aiCheck.codes as Record<string, string>),
        },
      },
    );
  }
  // fetch() network failure (offline, aborted, nginx 504 without JSON body as TypeError, etc.)
  return mapAiFormError(
    { network: true },
    {
      slowUpstream: t.aiCheck.slowUpstream,
      chooseModel: t.aiSetup.errors.ai_model_required,
      unreachable: t.aiCheck.codes.unreachable,
      tooMany: t.aiCheck.tooMany,
      generic: t.errors.generic,
      byDetail: {},
    },
  );
}

function statusLabel(result: AiCheckResult): string {
  if (result.ok && result.code === 'choose_model') {
    return t.aiCheck.serverReachable(result.models?.length ?? 0);
  }
  if (result.ok) return t.aiCheck.ok;
  const code = result.code ?? '';
  const map = t.aiCheck.codes as Record<string, string>;
  return map[code] ?? t.aiCheck.failed;
}

function formFingerprint(body: AiFormBody): string {
  return JSON.stringify({
    provider: body.provider,
    base_url: body.base_url.trim(),
    model: body.model.trim(),
    api_key: body.api_key ? 'set' : body.keep_existing_key ? 'keep' : '',
  });
}

export default function AiSettings({ me, onMeChange }: { me: Me; onMeChange?: (m: Me) => void }) {
  const membership = currentMembership(me);
  const isOwner = membership?.role === 'owner';
  const [view, setView] = useState<AiSettingsView | null>(null);
  const [mode, setMode] = useState<Mode>('local');
  const [provider, setProvider] = useState<AiProvider>('ollama');
  const [baseUrl, setBaseUrl] = useState('');
  const [normalized, setNormalized] = useState<string | null>(null);
  const [model, setModel] = useState('');
  const [models, setModels] = useState<AiModelOption[]>([]);
  const [modelFilter, setModelFilter] = useState('');
  const [manualModel, setManualModel] = useState(false);
  const [apiKey, setApiKey] = useState('');
  const [showKey, setShowKey] = useState(false);
  const [replaceKey, setReplaceKey] = useState(false);
  const [cloudAck, setCloudAck] = useState(false);
  const [result, setResult] = useState<AiCheckResult | null>(null);
  const [checkedFp, setCheckedFp] = useState<string | null>(null);
  const [error, setError] = useState('');
  const [msg, setMsg] = useState('');
  const [busy, setBusy] = useState(false);
  const [slowHint, setSlowHint] = useState(false);
  const [stepUp, setStepUp] = useState<StepUpKind>(null);
  const slowTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const load = useCallback(async () => {
    try {
      const s = await getAiSettings();
      setView(s);
      const p = ((s.provider as AiProvider) || 'ollama') as AiProvider;
      const isLocal = p === 'ollama' || (!s.configured && !s.provider);
      const nextProvider = p === 'ollama' || CLOUD_PROVIDERS.includes(p) ? p : 'other';
      setMode(isLocal ? 'local' : 'cloud');
      setProvider(nextProvider);
      setBaseUrl(s.base_url || '');
      setModel(s.model || '');
      setNormalized(s.base_url);
      setReplaceKey(false);
      setApiKey('');
      setCloudAck(false);
      setCheckedFp(null);
      setModels([]);
      setModelFilter('');
      setManualModel(false);
      // Load the model list once when opening with saved settings (Ollama needs no key).
      if (s.can_edit && (s.base_url || nextProvider !== 'ollama')) {
        try {
          const listed = await listAiModelsCached(
            {
              provider: isLocal ? 'ollama' : nextProvider,
              base_url: s.base_url || '',
              model: s.model || '',
              keep_existing_key: s.has_api_key,
            },
            { listFn: listAiModels },
          );
          const next = afterModelRefresh(listed.models, s.model || '');
          setModels(next.models);
          setModel(next.model);
          setManualModel(next.manualModel);
          setNormalized(listed.normalized_url);
        } catch {
          /* list is best-effort on open */
        }
      }
    } catch (err) {
      setError(errorText(err));
    }
  }, []);

  useEffect(() => {
    if (!isOwner) return;
    void load();
  }, [isOwner, load]);

  useEffect(() => {
    if (!isOwner || !membership || !view?.configured || view.can_edit) return;
    // Read-only owners: still show live check of the saved endpoint.
    void checkAiConnection(membership.workspace_id)
      .then(setResult)
      .catch(() => undefined);
  }, [isOwner, membership, view]);

  useEffect(() => {
    return () => {
      if (slowTimer.current) clearTimeout(slowTimer.current);
    };
  }, []);

  function beginBusy() {
    setBusy(true);
    setSlowHint(false);
    setResult(null);
    if (slowTimer.current) clearTimeout(slowTimer.current);
    slowTimer.current = setTimeout(() => setSlowHint(true), 5000);
  }

  function endBusy() {
    setBusy(false);
    setSlowHint(false);
    if (slowTimer.current) {
      clearTimeout(slowTimer.current);
      slowTimer.current = null;
    }
  }

  function applyModels(listed: AiModelOption[], current = model) {
    const next = afterModelRefresh(listed, current);
    setModels(next.models);
    setModel(next.model);
    setManualModel(next.manualModel);
    return next;
  }

  async function refreshModelList(body: AiFormBody, force = false): Promise<AiModelOption[]> {
    const listed = await listAiModelsCached(body, { force, listFn: listAiModels });
    applyModels(listed.models, body.model);
    setNormalized(listed.normalized_url);
    return listed.models;
  }

  const formBody = useMemo((): AiFormBody => {
    const keep = Boolean(view?.has_api_key && !replaceKey && !apiKey);
    return {
      provider: mode === 'local' ? 'ollama' : provider,
      base_url: baseUrl,
      model: model.trim(),
      api_key: apiKey.trim() || null,
      keep_existing_key: keep,
    };
  }, [mode, provider, baseUrl, model, apiKey, replaceKey, view?.has_api_key]);

  const canSave =
    Boolean(view?.can_edit) &&
    Boolean(model.trim()) &&
    checkedFp !== null &&
    checkedFp === formFingerprint(formBody) &&
    result?.ok === true &&
    (mode === 'local' || cloudAck);

  async function previewNormalize() {
    if (!view?.can_edit) return;
    try {
      const out = await normalizeAiUrl({
        provider: mode === 'local' ? 'ollama' : provider,
        base_url: baseUrl,
      });
      setNormalized(out.url);
      setError('');
    } catch (err) {
      setNormalized(null);
      setError(errorText(err));
    }
  }

  async function runFormCheck() {
    if (!view?.can_edit) return;
    beginBusy();
    setError('');
    setMsg('');
    try {
      const body = formBody;
      // Always reload models first; keep the current selection when it is still listed.
      let listed: AiModelOption[] = [];
      try {
        listed = await refreshModelList(body);
      } catch (err) {
        setCheckedFp(null);
        setError(errorText(err));
        return;
      }
      const selected = afterModelRefresh(listed, body.model).model;
      if (!selected.trim()) {
        setResult({
          ok: true,
          code: 'choose_model',
          host: null,
          model: null,
          http_status: 200,
          latency_ms: null,
          detail: null,
          models: listed,
        });
        setCheckedFp(null);
        return;
      }
      const checkBody = { ...body, model: selected };
      const check = await checkAiForm(checkBody);
      setResult(check);
      if (check.ok) {
        setCheckedFp(formFingerprint(checkBody));
      } else {
        setCheckedFp(null);
      }
    } catch (err) {
      setCheckedFp(null);
      setError(errorText(err));
    } finally {
      endBusy();
    }
  }

  async function runRefreshListOnly() {
    if (!view?.can_edit || busy) return;
    beginBusy();
    setError('');
    try {
      await refreshModelList(formBody, true);
    } catch (err) {
      setError(errorText(err));
    } finally {
      endBusy();
    }
  }

  async function confirmStepUp(password: string, code: string): Promise<string | null> {
    beginBusy();
    setError('');
    try {
      if (stepUp === 'save') {
        const needsPassword = Boolean(apiKey.trim());
        await saveAiSettings({
          ...formBody,
          mfa_code: code,
          current_password: needsPassword ? password : undefined,
          cloud_acknowledged: mode === 'cloud' ? cloudAck : false,
        });
        setMsg(t.aiSetup.saved);
      } else if (stepUp === 'reset') {
        await resetAiSettings({ mfa_code: code, current_password: password });
        setMsg(t.aiSetup.resetDone);
      } else if (stepUp === 'remove-key') {
        await removeAiKey({ mfa_code: code, current_password: password });
        setMsg(t.aiSetup.keyRemoved);
      }
      setStepUp(null);
      clearModelsListCache();
      await load();
      if (onMeChange) {
        const next = await fetchMe();
        if (next) onMeChange(next);
      }
      return null;
    } catch (err) {
      return errorText(err);
    } finally {
      endBusy();
    }
  }

  if (!isOwner) return null;

  const setupUrl = installDocUrl('docs/INSTALL.md', 'docs/he/INSTALL.md', LOCALE) + '#13-optional-ai-writing-assistant';
  const checkDocUrl = installAiCheckDocUrl(LOCALE);
  const sourceLabel = view?.source === 'settings' ? t.aiSetup.sourceSettings : t.aiSetup.sourceEnv;
  const keyHint =
    view?.has_api_key && view.api_key_last4
      ? t.aiSetup.keySaved(view.api_key_last4)
      : null;
  const selectValue = manualModel
    ? MODEL_OTHER
    : models.some((m) => m.id === model)
      ? model
      : model
        ? MODEL_OTHER
        : '';
  const visibleModels = filterModels(models, modelFilter);
  const showModelFilter = models.length > MODEL_FILTER_THRESHOLD;

  return (
    <section className="card ai-setup" style={{ marginTop: '1.25rem' }}>
      <h2>{t.aiCheck.title}</h2>
      <p className="muted">{t.aiSetup.hint}</p>
      {view && (
        <p className="muted small" role="status">
          <bdi>{sourceLabel}</bdi>
          {view.host && (
            <>
              {' · '}
              <bdi dir="ltr">{view.host}</bdi>
            </>
          )}
          {view.model && (
            <>
              {' · '}
              <bdi dir="ltr">{view.model}</bdi>
            </>
          )}
        </p>
      )}

      {!view?.can_edit && (
        <>
          {!view?.configured && (
            <p className="muted small">
              {t.aiCheck.notConfigured}{' '}
              <a href={setupUrl} target="_blank" rel="noreferrer noopener">
                {t.aiCheck.setupLink}
              </a>
            </p>
          )}
          {result && (
            <p role="status">
              <strong className={result.ok ? 'ok' : 'error'}>{statusLabel(result)}</strong>
              {result.latency_ms != null && <> · {t.aiCheck.latency(result.latency_ms)}</>}
            </p>
          )}
          {view && !view.instance_owner && view.unowned_workspaces.length > 0 && (
            <p className="muted small">{t.aiSetup.readOnlyOtherWorkspaces(view.unowned_workspaces.join(', '))}</p>
          )}
        </>
      )}

      {view?.can_edit && (
        <div className="stack ai-setup-fields" style={{ gap: '0.75rem' }}>
          <div className="row gap" role="group" aria-label={t.aiSetup.modeLabel}>
            <button
              type="button"
              className={mode === 'local' ? 'primary button' : 'secondary button'}
              onClick={() => {
                setMode('local');
                setProvider('ollama');
                setCheckedFp(null);
              }}
            >
              {t.aiSetup.localOllama}
            </button>
            <button
              type="button"
              className={mode === 'cloud' ? 'primary button' : 'secondary button'}
              onClick={() => {
                setMode('cloud');
                if (provider === 'ollama') setProvider('openrouter');
                setCheckedFp(null);
              }}
            >
              {t.aiSetup.cloud}
            </button>
          </div>

          {mode === 'local' && (
            <label className="ai-field">
              <span className="ai-field-label">{t.aiSetup.address}</span>
              <input
                dir="ltr"
                placeholder="http://192.168.1.186:11434" // privacy-allow: example LAN
                value={baseUrl}
                onChange={(e) => {
                  setBaseUrl(e.target.value);
                  setCheckedFp(null);
                }}
                onBlur={() => void previewNormalize()}
                autoComplete="off"
              />
              <span className="muted small">{t.aiSetup.addressHint}</span>
              {normalized && (
                <span className="muted small ai-field-full">
                  {t.aiSetup.fullAddress}: <bdi dir="ltr">{normalized}</bdi>
                </span>
              )}
            </label>
          )}

          {mode === 'cloud' && (
            <>
              <label className="ai-field">
                <span className="ai-field-label">{t.aiSetup.provider}</span>
                <select
                  value={provider}
                  onChange={(e) => {
                    setProvider(e.target.value as AiProvider);
                    setCheckedFp(null);
                    setCloudAck(false);
                  }}
                >
                  <option value="openrouter">OpenRouter</option>
                  <option value="openai">OpenAI</option>
                  <option value="anthropic">Anthropic</option>
                  <option value="other">{t.aiSetup.otherProvider}</option>
                </select>
              </label>
              {(provider === 'other' || provider === 'openrouter' || provider === 'openai' || provider === 'anthropic') && (
                <label className="ai-field">
                  <span className="ai-field-label">{t.aiSetup.baseUrl}</span>
                  <input
                    dir="ltr"
                    placeholder={provider === 'other' ? 'https://example.com/v1' : t.aiSetup.baseUrlOptional}
                    value={baseUrl}
                    onChange={(e) => {
                      setBaseUrl(e.target.value);
                      setCheckedFp(null);
                    }}
                    onBlur={() => void previewNormalize()}
                    autoComplete="off"
                  />
                  {normalized && (
                    <span className="muted small ai-field-full">
                      {t.aiSetup.fullAddress}: <bdi dir="ltr">{normalized}</bdi>
                    </span>
                  )}
                </label>
              )}
              <label className="ai-field">
                <span className="ai-field-label">{t.aiSetup.apiKey}</span>
                {keyHint && !replaceKey && (
                  <span className="muted small">
                    {keyHint}{' '}
                    <button type="button" className="link" onClick={() => setReplaceKey(true)}>
                      {t.aiSetup.replaceKey}
                    </button>
                  </span>
                )}
                {(replaceKey || !view.has_api_key) && (
                  <div className="row gap">
                    <input
                      type={showKey ? 'text' : 'password'}
                      dir="ltr"
                      autoComplete="new-password"
                      value={apiKey}
                      onChange={(e) => {
                        setApiKey(e.target.value);
                        setCheckedFp(null);
                      }}
                    />
                    <button type="button" className="secondary button" onClick={() => setShowKey((v) => !v)}>
                      {showKey ? t.aiSetup.hideKey : t.aiSetup.showKey}
                    </button>
                  </div>
                )}
                {KEY_LINKS[provider] && (
                  <a className="small" href={KEY_LINKS[provider]} target="_blank" rel="noreferrer noopener">
                    {t.aiSetup.getKey}
                  </a>
                )}
              </label>
              <label className="row gap" style={{ alignItems: 'flex-start' }}>
                <input type="checkbox" checked={cloudAck} onChange={(e) => setCloudAck(e.target.checked)} />
                <span>{t.aiSetup.cloudWarning}</span>
              </label>
            </>
          )}

          <div className="ai-field">
            <span className="ai-field-label" id="ai-model-label">
              {t.aiSetup.model}
            </span>
            {showModelFilter && (
              <input
                className="ai-model-filter"
                dir="ltr"
                aria-label={t.aiSetup.filterModels}
                placeholder={t.aiSetup.filterModels}
                value={modelFilter}
                onChange={(e) => setModelFilter(e.target.value)}
                autoComplete="off"
              />
            )}
            <div className="ai-model-row">
              {models.length > 0 ? (
                <select
                  dir="ltr"
                  aria-labelledby="ai-model-label"
                  value={selectValue}
                  onChange={(e) => {
                    const v = e.target.value;
                    if (v === MODEL_OTHER) {
                      setManualModel(true);
                      setCheckedFp(null);
                      return;
                    }
                    setManualModel(false);
                    setModel(v);
                    setCheckedFp(null);
                  }}
                >
                  <option value="">{t.aiSetup.pickModel}</option>
                  {visibleModels.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.label}
                    </option>
                  ))}
                  <option value={MODEL_OTHER}>{t.aiSetup.modelOther}</option>
                </select>
              ) : (
                <input
                  dir="ltr"
                  aria-labelledby="ai-model-label"
                  value={model}
                  onChange={(e) => {
                    setModel(e.target.value);
                    setCheckedFp(null);
                  }}
                  placeholder="llama3.1:8b"
                  autoComplete="off"
                />
              )}
              <button
                type="button"
                className="secondary button"
                disabled={busy}
                onClick={() => void runRefreshListOnly()}
              >
                {t.aiSetup.refreshList}
              </button>
            </div>
            {models.length > 0 && (manualModel || selectValue === MODEL_OTHER) && (
              <input
                dir="ltr"
                value={model}
                onChange={(e) => {
                  setModel(e.target.value);
                  setManualModel(true);
                  setCheckedFp(null);
                }}
                placeholder={t.aiSetup.modelManual}
                autoComplete="off"
              />
            )}
          </div>

          {slowHint && busy && (
            <p className="muted small" role="status">
              {t.aiCheck.loadingModel}
            </p>
          )}
          {result && (
            <p role="status">
              <strong className={result.ok ? 'ok' : 'error'}>{statusLabel(result)}</strong>
              {result.code !== 'choose_model' && result.host && (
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
          )}
          {result && !result.ok && result.detail && (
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
      {msg && (
        <p className="ok" role="status">
          {msg}
        </p>
      )}

      <div className="row gap" style={{ marginTop: '0.75rem', flexWrap: 'wrap' }}>
        {view?.can_edit ? (
          <>
            <button type="button" className="secondary button" disabled={busy} onClick={() => void runFormCheck()}>
              {busy ? t.aiCheck.checking : t.aiCheck.checkNow}
            </button>
            <button type="button" className="primary button" disabled={busy || !canSave} onClick={() => setStepUp('save')}>
              {t.aiSetup.save}
            </button>
            <button type="button" className="secondary button" disabled={busy || view.source !== 'settings'} onClick={() => setStepUp('reset')}>
              {t.aiSetup.reset}
            </button>
            {view.has_api_key && (
              <button type="button" className="link" disabled={busy} onClick={() => setStepUp('remove-key')}>
                {t.aiSetup.removeKey}
              </button>
            )}
          </>
        ) : (
          <button
            type="button"
            className="secondary button"
            disabled={busy || !view?.configured || !membership}
            onClick={() => {
              if (!membership) return;
              beginBusy();
              void checkAiConnection(membership.workspace_id)
                .then(setResult)
                .catch((err) => setError(errorText(err)))
                .finally(() => endBusy());
            }}
          >
            {busy ? t.aiCheck.checking : t.aiCheck.checkNow}
          </button>
        )}
        <a className="small" href={checkDocUrl} target="_blank" rel="noreferrer noopener">
          {t.aiCheck.docsLink}
        </a>
      </div>

      {stepUp && (
        <AiStepUp
          title={
            stepUp === 'save' ? t.aiSetup.save : stepUp === 'reset' ? t.aiSetup.reset : t.aiSetup.removeKey
          }
          needPassword={stepUp !== 'save' || Boolean(apiKey.trim())}
          busy={busy}
          onCancel={() => setStepUp(null)}
          onConfirm={confirmStepUp}
        />
      )}
    </section>
  );
}

function AiStepUp({
  title,
  needPassword,
  busy,
  onCancel,
  onConfirm,
}: {
  title: string;
  needPassword: boolean;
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
        {needPassword && (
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
        )}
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
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <div className="row-between">
          <button type="button" className="link" onClick={onCancel} disabled={busy || submitting}>
            {t.settings.cancel}
          </button>
          <button
            type="submit"
            className="primary"
            disabled={busy || submitting || (needPassword && password.length < 1) || code.trim().length < 6}
          >
            {t.mfa.confirm}
          </button>
        </div>
      </form>
    </dialog>
  );
}
