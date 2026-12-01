import { useCallback, useEffect, useState } from 'react';
import {
  ApiError,
  clearWebhookDeliveries,
  deleteWebhook,
  getWebhook,
  listWebhookDeliveries,
  rotateWebhookSecret,
  saveWebhook,
  testWebhook,
  type WebhookConfig,
  type WebhookDelivery,
} from './api';
import { t } from './i18n';
import { askConfirm } from './dialogs';
import { formatDateTime } from './dates';
import { ClearPanel, ListTools, SelectAll, SelectionBar, useSelection } from './ClearTools';

/**
 * Plain http:// to a public address sends the signed payload (and, when turned on, post text and names)
 * unencrypted across the internet. Private addresses and single-label or .local/.lan/.internal names
 * (n8n next to Heardloop) are fine; the server still applies its own address rules.
 */
export function plainHttpToPublicHost(raw: string): boolean {
  let u: URL;
  try {
    u = new URL(raw.trim());
  } catch {
    return false;
  }
  if (u.protocol !== 'http:') return false;
  const host = u.hostname.replace(/^\[|\]$/g, '').toLowerCase();
  if (host.includes(':')) return !/^(fc|fd|fe80|::1$)/.test(host); // IPv6 unique-local / link-local / loopback
  if (!host.includes('.') || /\.(local|lan|internal|home\.arpa)$/.test(host)) return false;
  const v4 = host.match(/^(\d+)\.(\d+)\.(\d+)\.(\d+)$/);
  if (v4) {
    const [a, b] = [Number(v4[1]), Number(v4[2])];
    const priv = a === 10 || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168) || a === 127;
    return !priv;
  }
  return true;
}

function errorText(err: unknown): string {
  if (err instanceof ApiError) {
    const known = (t.errors as Record<string, string>)[err.detail];
    if (known) return known;
    if (err.status === 422) return t.webhook.invalidUrl;
  }
  return t.errors.generic;
}

/** Owner-only: outgoing webhook (e.g. n8n) with an HMAC signing secret shown once. */
export default function WebhookSettings({ workspaceId }: { workspaceId: string }) {
  const [config, setConfig] = useState<WebhookConfig | null>(null);
  const [url, setUrl] = useState('');
  const [includeText, setIncludeText] = useState(false);
  const [secret, setSecret] = useState<string | null>(null);
  const [deliveries, setDeliveries] = useState<WebhookDelivery[]>([]);
  const [msg, setMsg] = useState<{ ok?: string; error?: string }>({});
  const [busy, setBusy] = useState(false);
  const picked = useSelection<number>();

  const load = useCallback(() => {
    getWebhook(workspaceId)
      .then((c) => {
        setConfig(c);
        setUrl(c.url ?? '');
        setIncludeText(c.include_text);
      })
      .catch((e) => setMsg({ error: errorText(e) }));
    listWebhookDeliveries(workspaceId).then(setDeliveries).catch(() => setDeliveries([]));
  }, [workspaceId]);
  const reloadDeliveries = () =>
    listWebhookDeliveries(workspaceId)
      .then((list) => {
        setDeliveries(list);
        picked.keep(list.map((d) => d.id));
      })
      .catch(() => setDeliveries([]));
  // Queued deliveries are the outbox: they cannot be picked or cleared.
  const finishedIds = deliveries.filter((d) => d.status !== 'pending').map((d) => d.id);

  useEffect(load, [load]);

  async function run(action: () => Promise<WebhookConfig | unknown>, ok: string) {
    setBusy(true);
    setMsg({});
    try {
      const res = await action();
      if (res && typeof res === 'object' && 'secret' in res) setSecret((res as WebhookConfig).secret ?? null);
      setMsg({ ok });
      load();
    } catch (err) {
      setMsg({ error: errorText(err) });
    } finally {
      setBusy(false);
    }
  }

  const fmt = { format: (d: Date) => formatDateTime(d) };

  return (
    <section className="card">
      <h2>{t.webhook.title}</h2>
      <p className="muted small">{t.webhook.hint}</p>
      <div className="form wide">
        <label>
          {t.webhook.url}
          <input dir="ltr" value={url} placeholder="https://" maxLength={2048} onChange={(e) => setUrl(e.target.value)} />
        </label>
        {plainHttpToPublicHost(url) && (
          <p className="warn-text small" role="status">
            {t.webhook.plainHttpWarning}
          </p>
        )}
        <label className="check">
          <input type="checkbox" checked={includeText} onChange={(e) => setIncludeText(e.target.checked)} />
          {t.webhook.includeText}
        </label>
      </div>
      <div className="actions">
        <button
          type="button"
          className="primary"
          disabled={busy || !url.trim()}
          onClick={() => run(() => saveWebhook(workspaceId, url.trim(), includeText), t.settings.saved)}
        >
          {t.settings.save}
        </button>
        {config?.configured && (
          <>
            <button type="button" disabled={busy} onClick={() => run(() => testWebhook(workspaceId), t.webhook.testQueued)}>
              {t.webhook.test}
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={async () => {
                if (await askConfirm(t.webhook.confirmRotate)) void run(() => rotateWebhookSecret(workspaceId), t.webhook.rotated);
              }}
            >
              {t.webhook.rotate}
            </button>
            <button
              type="button"
              className="link danger"
              disabled={busy}
              onClick={async () => {
                if (await askConfirm(t.webhook.confirmRemove, { danger: true })) {
                  void run(async () => {
                    await deleteWebhook(workspaceId);
                    setSecret(null);
                  }, t.webhook.removed);
                }
              }}
            >
              {t.webhook.remove}
            </button>
          </>
        )}
      </div>
      {secret && (
        <div className="recovery">
          <strong>{t.webhook.secretOnce}</strong>
          <pre dir="ltr" className="secret">{secret}</pre>
          <p className="muted small">{t.webhook.verifyHint}</p>
        </div>
      )}
      {deliveries.length > 0 && (
        <>
          <div className="list-heading">
            <h3>{t.webhook.recent}</h3>
            <ClearPanel
              hint={t.webhook.clearHint}
              confirmAll={t.webhook.clearConfirmAll}
              confirmBefore={t.webhook.clearConfirmBefore}
              done={t.webhook.cleared}
              errorText={errorText}
              onClear={async (mode, before) => {
                const res = await clearWebhookDeliveries(workspaceId, mode === 'all' ? { all: true } : { before: before ?? '' });
                await reloadDeliveries();
                return res.deleted;
              }}
            />
          </div>
          <ListTools show={finishedIds.length > 0}>
            <SelectAll keys={finishedIds} selection={picked} />
            <SelectionBar
              count={picked.size}
              confirmText={t.webhook.clearConfirmSelected}
              onCancel={picked.clear}
              onClear={async () => {
                try {
                  const res = await clearWebhookDeliveries(workspaceId, { ids: [...picked.picked] });
                  setMsg({ ok: t.webhook.cleared(res.deleted) });
                  await reloadDeliveries();
                } catch (e) {
                  setMsg({ error: errorText(e) });
                }
              }}
            />
          </ListTools>
          <div className="table-wrap">
            <table className="table small">
              <thead>
                <tr>
                  <th>
                    <span className="visually-hidden">{t.clear.selectItem}</span>
                  </th>
                  <th>{t.settings.when}</th>
                  <th>{t.webhook.colEvent}</th>
                  <th>{t.webhook.colStatus}</th>
                  <th>{t.webhook.colResult}</th>
                </tr>
              </thead>
              <tbody>
                {deliveries.map((d) => (
                  <tr key={d.id} className={picked.has(d.id) ? 'picked' : undefined}>
                    <td className="pick">
                      {d.status !== 'pending' && (
                        <input
                          type="checkbox"
                          checked={picked.has(d.id)}
                          onChange={() => picked.toggle(d.id)}
                          aria-label={`${t.clear.selectItem}: ${d.event} · ${fmt.format(new Date(d.created_at))}`}
                        />
                      )}
                    </td>
                    <td>{fmt.format(new Date(d.created_at))}</td>
                    <td><bdi dir="ltr">{d.event}</bdi></td>
                    <td className={d.status === 'failed' ? 'danger' : d.status === 'sent' ? 'ok-text' : ''}>
                      {t.webhook.statuses[d.status]}
                    </td>
                    <td><bdi dir="ltr">{d.last_status_code ?? d.last_error ?? ''}</bdi></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      {msg.error && <p className="error" role="alert">{msg.error}</p>}
      {msg.ok && <p className="ok" role="status">{msg.ok}</p>}
    </section>
  );
}
