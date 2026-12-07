import { useCallback, useEffect, useState } from 'react';
import { ClearPanel, ListTools, SelectAll, SelectionBar, useSelection } from './ClearTools';
import ShowMore, { SHOW_FIRST } from './ShowMore';
import {
  dismissNotifications,
  getNotificationPrefs,
  listNotifications,
  markAllNotificationsRead,
  markNotificationRead,
  setNotificationPrefs,
  type AppNotification,
  type Me,
} from './api';
import { t } from './i18n';
import { formatDateTime } from './dates';
import { publishErrorReasonLabel } from './publishErrors';
import type { NavParams } from './nav';

function describe(n: AppNotification): string {
  const d = n.data as Record<string, string | null | undefined>;
  const who = d.actor_name ?? '';
  switch (n.kind) {
    case 'post.submitted':
      return t.notifications.kinds.submitted(who);
    case 'post.approved':
      return t.notifications.kinds.approved(who);
    case 'post.rejected':
      return t.notifications.kinds.rejected(who, d.comment ?? '');
    case 'post.published':
      return t.notifications.kinds.published;
    case 'post.failed':
      return t.notifications.kinds.failed(publishErrorReasonLabel(d.error ?? ''));
    case 'account.expiring':
      return t.notifications.kinds.expiring(d.account_name ?? '', (d.expires_at ?? '').slice(0, 10));
    case 'account.reconnect_needed':
      return t.notifications.kinds.reconnectNeeded(publishErrorReasonLabel(d.reason ?? ''));
    case 'digest.weekly': {
      const formatKey = String(d.suggested_format ?? '');
      const formatLabel =
        (t.calendar.formats as Record<string, string>)[formatKey] ?? (formatKey || undefined);
      return t.notifications.kinds.digest(
        Number(d.published_last_week ?? 0),
        Number(d.scheduled_this_week ?? 0),
        Number(d.unmeasured ?? 0),
        Number(d.streak_weeks ?? 0) || undefined,
        formatLabel,
      );
    }
    case 'backup.stale':
      return d.reason === 'missing'
        ? t.notifications.kinds.backupMissing
        : t.notifications.kinds.backupStale(Math.round(Number(d.age_hours ?? 0)));
    case 'backup.failed':
      return t.notifications.kinds.backupFailed(d.error ?? '');
    case 'app.update_available':
      return t.notifications.kinds.updateAvailable(d.latest ?? '');
    case 'security.password_changed':
      return t.notifications.kinds.securityPasswordChanged;
    case 'security.mfa_enabled':
      return t.notifications.kinds.securityMfaEnabled;
    case 'security.mfa_disabled':
      return t.notifications.kinds.securityMfaDisabled;
    case 'security.recovery_codes_regenerated':
      return t.notifications.kinds.securityCodesRegenerated;
    case 'security.recovery_codes_reset':
      return t.notifications.kinds.securityCodesReset;
    case 'security.sessions_revoked':
      return t.notifications.kinds.securitySessionsRevoked(Number(d.count ?? 1));
    case 'security.workspace_added':
      return t.notifications.kinds.securityWorkspaceAdded(
        t.roles[(d.role ?? 'viewer') as keyof typeof t.roles] ?? d.role ?? '',
      );
    default:
      return n.kind;
  }
}

export default function Notifications({
  me,
  onOpenPost,
  onOpenSection,
  onUnreadChange,
}: {
  me: Me;
  onOpenPost: (postId: string) => void;
  onOpenSection: (section: 'accounts' | 'reports' | 'settings', params?: NavParams) => void;
  onUnreadChange: (n: number) => void;
}) {
  const [items, setItems] = useState<AppNotification[]>([]);
  const [prefs, setPrefs] = useState<{ email_notifications: boolean; email_available: boolean } | null>(null);
  const [error, setError] = useState('');
  const [ok, setOk] = useState('');
  const picked = useSelection<string>();
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});

  const load = useCallback(() => {
    return listNotifications()
      .then((page) => {
        setItems(page.items);
        picked.keep(page.items.map((n) => n.id));
        onUnreadChange(page.unread);
      })
      .catch(() => setError(t.errors.generic));
  }, [onUnreadChange]);

  useEffect(() => {
    void load();
    getNotificationPrefs().then(setPrefs).catch(() => setPrefs(null));
  }, [load]);

  const fmt = { format: (d: Date) => formatDateTime(d) };

  async function open(n: AppNotification) {
    if (!n.read_at) {
      await markNotificationRead(n.id).catch(() => undefined);
      load();
    }
    if (n.kind === 'account.expiring' || n.kind === 'account.reconnect_needed') onOpenSection('accounts');
    else if (n.kind === 'digest.weekly') onOpenSection('reports');
    else if (n.kind === 'backup.stale' || n.kind === 'backup.failed') onOpenSection('settings', { tab: 'backup' });
    else if (n.kind.startsWith('security.')) onOpenSection('settings', { tab: 'security' });
    else if (n.kind === 'app.update_available') onOpenSection('settings', { tab: 'about' });
    else if (n.post_id) onOpenPost(n.post_id);
  }

  async function toggleEmail(value: boolean) {
    try {
      setPrefs(await setNotificationPrefs(value));
    } catch {
      setError(t.errors.generic);
    }
  }

  const unread = items.filter((n) => !n.read_at).length;
  // Unread first, then read ones from the last 30 days; older read ones fold away.
  const cutoff = Date.now() - 30 * 24 * 3600 * 1000;
  const groups = [
    { key: 'new', title: t.notifications.groupNew, list: items.filter((n) => !n.read_at) },
    { key: 'earlier', title: t.notifications.groupEarlier, list: items.filter((n) => n.read_at && Date.parse(n.created_at) >= cutoff) },
  ];
  const older = items.filter((n) => n.read_at && Date.parse(n.created_at) < cutoff);
  // Each group shows its newest few; the rest on request.
  const renderList = (key: string, list: AppNotification[]) => {
    const all = !!expanded[key];
    return (
      <>
        <ul className="queue notif-list" id={`notif-${key}`}>
          {(all ? list : list.slice(0, SHOW_FIRST)).map((n) => (
            <li key={n.id} className={picked.has(n.id) ? 'notif-row picked' : 'notif-row'}>
              <input
                type="checkbox"
                className="notif-pick"
                checked={picked.has(n.id)}
                onChange={() => picked.toggle(n.id)}
                aria-label={`${t.clear.selectItem}: ${describe(n)}`}
              />
              <button type="button" className={n.read_at ? 'notif' : 'notif unread'} onClick={() => void open(n)}>
                <span className="notif-dot" aria-hidden="true" />
                <span className="notif-text" dir="auto">
                  {describe(n)}
                </span>
                <span className="muted small">{fmt.format(new Date(n.created_at))}</span>
              </button>
            </li>
          ))}
        </ul>
        <ShowMore
          total={list.length}
          expanded={all}
          onToggle={() => setExpanded((e) => ({ ...e, [key]: !all }))}
          controls={`notif-${key}`}
        />
      </>
    );
  };
  const shownIds = [
    ...groups.flatMap((g) => (expanded[g.key] ? g.list : g.list.slice(0, SHOW_FIRST))),
    ...(expanded.older ? (expanded.olderList ? older : older.slice(0, SHOW_FIRST)) : []),
  ].map((n) => n.id);

  return (
    <section className="card">
      <div className="list-heading">
        <h2>{t.notifications.title}</h2>
        <div className="list-heading-actions">
          {unread > 0 && (
            <button
              type="button"
              className="link"
              onClick={() => markAllNotificationsRead().then(load).catch(() => setError(t.errors.generic))}
            >
              {t.notifications.markAll}
            </button>
          )}
        </div>
        {items.length > 0 && (
          <ClearPanel
            hint={t.notifications.clearHint}
            confirmAll={t.notifications.clearConfirmAll}
            confirmBefore={t.notifications.clearConfirmBefore}
            done={t.notifications.cleared}
            errorText={() => t.errors.generic}
            onClear={async (mode, before) => {
              const res = await dismissNotifications(mode === 'all' ? { all: true } : { before: before ?? '' });
              await load();
              return res.dismissed;
            }}
          />
        )}
      </div>
      {prefs && (
        <label className="check small">
          <input
            type="checkbox"
            checked={prefs.email_notifications}
            disabled={!prefs.email_available}
            onChange={(e) => void toggleEmail(e.target.checked)}
          />
          {t.notifications.emailMe(me.user.email)}
          {!prefs.email_available && <span className="muted"> · {t.notifications.emailOff}</span>}
        </label>
      )}
      {items.length === 0 && <p className="muted">{t.notifications.none}</p>}
      <ListTools show={items.length > 0}>
          <SelectAll keys={shownIds} selection={picked} />
          <SelectionBar
            count={picked.size}
            confirmText={t.notifications.clearConfirmSelected}
            onCancel={picked.clear}
            onClear={async () => {
              try {
                const res = await dismissNotifications({ ids: [...picked.picked] });
                setOk(t.notifications.cleared(res.dismissed));
                await load();
              } catch {
                setError(t.errors.generic);
              }
            }}
          />
      </ListTools>
      {ok && (
        <p className="ok" role="status">
          {ok}
        </p>
      )}
      {groups.map(
        (g) =>
          g.list.length > 0 && (
            <div key={g.key}>
              <h3 className="notif-group">
                {g.title} <span className="muted">({g.list.length})</span>
              </h3>
              {renderList(g.key, g.list)}
            </div>
          ),
      )}
      {older.length > 0 && (
        <details className="notif-older" onToggle={(e) => {
            const open = e.currentTarget.open; // read now: the event target is gone when the updater runs
            setExpanded((x) => ({ ...x, older: open }));
          }}>
          <summary>{t.notifications.groupOlder(older.length)}</summary>
          {renderList('olderList', older)}
        </details>
      )}
      {error && <p className="error" role="alert">{error}</p>}
    </section>
  );
}
