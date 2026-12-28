import { useCallback, useEffect, useMemo, useState, type KeyboardEvent } from 'react';
import {
  ApiError,
  createCampaign,
  deleteCampaign,
  listAudiences,
  listCampaigns,
  updateCampaign,
  type Audience,
  type Campaign,
  type CampaignInput,
  type CampaignStatus,
  type Me,
  type PostStatus,
} from './api';
import { t } from './i18n';
import { askConfirm } from './dialogs';
import { DateInput } from './DateInputs';
import { formatDate, formatDay } from './dates';
import { replaceUrl, sectionUrl } from './nav';
import LoadMore from './LoadMore';
import ShowMore, { SHOW_FIRST } from './ShowMore';
import { usePostPages } from './usePostPages';
import { truncateCodePoints } from './textCut';
import { currentMembership } from './workspace';

const STATUSES: CampaignStatus[] = ['planned', 'active', 'completed', 'archived'];
const COLORS = ['#2563eb', '#16a34a', '#dc2626', '#9333ea', '#ea580c', '#0891b2', '#ca8a04', '#64748b'];

const empty = (): CampaignInput => ({
  name: '',
  goal: null,
  audience: null,
  audience_id: null,
  start_date: null,
  end_date: null,
  tags: [],
  color: COLORS[0],
  status: 'planned',
});

function errorText(err: unknown): string {
  if (err instanceof ApiError) {
    const known = (t.errors as Record<string, string>)[err.detail];
    if (known) return known;
    if (err.status === 422) return t.errors.invalid;
  }
  return t.errors.generic;
}

function fromCampaign(c: Campaign): CampaignInput {
  const { name, goal, audience, audience_id, start_date, end_date, tags, color, status } = c;
  return { name, goal, audience, audience_id, start_date, end_date, tags, color, status };
}

export default function Campaigns({
  me,
  onOpenPost,
  onOpenAudiences,
}: {
  me: Me;
  onOpenPost: (postId: string) => void;
  onOpenAudiences?: () => void;
}) {
  const membership = currentMembership(me);
  const wsId = membership?.workspace_id ?? '';
  const canWrite = membership?.role === 'owner' || membership?.role === 'editor' || membership?.role === 'approver';

  const [items, setItems] = useState<Campaign[]>([]);
  const [showArchived, setShowArchived] = useState(false);
  const [selected, setSelected] = useState<Campaign | null>(null);
  // The editor shows only for a picked campaign or after "New campaign", not as an empty form on arrival.
  const [creating, setCreating] = useState(false);
  const [search, setSearch] = useState('');
  const [allDone, setAllDone] = useState(false);
  // An open campaign shows either its details (the form) or its posts, not both stacked into one long page.
  const [detailTab, setDetailTab] = useState<'details' | 'posts'>('posts');
  const [allPosts, setAllPosts] = useState(false);
  // ?campaign=<id> from a shared link or a reload; applied once the list arrives.
  const [wanted, setWanted] = useState(() => new URLSearchParams(window.location.search).get('campaign'));
  const [form, setForm] = useState<CampaignInput>(empty);
  const [tagsText, setTagsText] = useState('');
  const postPages = usePostPages(wsId, selected ? { campaign_id: selected.id } : null);
  const posts = postPages.items;
  const [audiences, setAudiences] = useState<Audience[]>([]);
  const [msg, setMsg] = useState<{ ok?: string; error?: string }>({});
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    if (!wsId) return;
    listCampaigns(wsId, showArchived)
      .then((list) => {
        setItems(list);
        setSelected((cur) => {
          const id = cur?.id ?? wanted;
          return id ? (list.find((c) => c.id === id) ?? null) : null;
        });
        setWanted(null);
      })
      .catch((e) => setMsg({ error: errorText(e) }));
  }, [wsId, showArchived]); // `wanted` is only read on the first load

  useEffect(load, [load]);

  useEffect(() => {
    if (!wsId) return;
    listAudiences(wsId).then(setAudiences).catch(() => setAudiences([]));
  }, [wsId]);

  useEffect(() => {
    replaceUrl(sectionUrl('campaigns', selected ? { campaign: selected.id } : {}));
    if (!selected) return;
    setForm(fromCampaign(selected));
    setTagsText(selected.tags.join(', '));
  }, [selected?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  // Open campaigns (planned, active) are all listed; finished ones (completed, archived) are history.
  const shown = useMemo(() => {
    const q = search.trim().toLowerCase();
    return q
      ? items.filter((c) => c.name.toLowerCase().includes(q) || c.tags.some((tag) => tag.toLowerCase().includes(q)))
      : items;
  }, [items, search]);
  const openItems = shown.filter((c) => c.status === 'planned' || c.status === 'active');
  const doneItems = shown.filter((c) => c.status === 'completed' || c.status === 'archived');

  if (!membership) return <p className="muted">{t.settings.noWorkspace}</p>;

  const fmtDate = (value: string | null) => (value ? formatDay(value) : '');

  function startNew() {
    setSelected(null);
    setCreating(true);
    setForm(empty());
    setTagsText('');
    setMsg({});
  }

  async function run(action: () => Promise<Campaign | void>, ok: string) {
    setBusy(true);
    setMsg({});
    try {
      const result = await action();
      setSelected(result ?? null);
      setCreating(false);
      setMsg({ ok });
      load();
    } catch (err) {
      setMsg({ error: errorText(err) });
    } finally {
      setBusy(false);
    }
  }

  function save() {
    const body: CampaignInput = {
      ...form,
      name: form.name.trim(),
      goal: form.goal?.trim() || null,
      audience: form.audience?.trim() || null,
      start_date: form.start_date || null,
      end_date: form.end_date || null,
      tags: tagsText
        .split(/[,\s]+/)
        .map((s) => s.replace(/^#/, '').trim())
        .filter(Boolean),
    };
    if (!body.name) return setMsg({ error: t.campaigns.nameRequired });
    void run(
      () => (selected ? updateCampaign(wsId, selected.id, body) : createCampaign(wsId, body)),
      t.campaigns.saved,
    );
  }

  const total = (c: Campaign) => Object.values(c.post_counts).reduce((a, b) => a + (b ?? 0), 0);
  const editable = canWrite;

  /** Arrow keys switch between the two tabs (either arrow, so right-to-left works the same). */
  function onTabKey(e: KeyboardEvent<HTMLButtonElement>) {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(e.key)) return;
    e.preventDefault();
    const next = e.key === 'Home' ? 'posts' : e.key === 'End' ? 'details' : detailTab === 'posts' ? 'details' : 'posts';
    setDetailTab(next);
    document.getElementById(`camp-tab-${next}`)?.focus();
  }

  /** One campaign in the list: colour, name, then status, dates and post count on one line. */
  const campaignItem = (c: Campaign) => (
    <li key={c.id}>
      <button
        type="button"
        className={selected?.id === c.id ? 'post-item active' : 'post-item'}
        aria-current={selected?.id === c.id ? 'true' : undefined}
        onClick={() => {
          setSelected(c);
          setCreating(false);
          setAllPosts(false);
          setMsg({});
        }}
      >
        <span className="camp-title">
          <span className="dot-color" style={{ background: c.color }} aria-hidden="true" />
          <span dir="auto">{c.name}</span>
        </span>
        <span className="muted small">
          {t.campaigns.statuses[c.status]}
          {c.start_date && (
            <>
              {' · '}
              <bdi>
                {fmtDate(c.start_date)}
                {c.end_date ? ` - ${fmtDate(c.end_date)}` : ''}
              </bdi>
            </>
          )}{' '}
          · {t.campaigns.postCount(total(c))}
        </span>
      </button>
    </li>
  );

  return (
    <div className="posts-layout">
      <section className="card posts-list">
        <div className="row-between">
          <h2>{t.campaigns.list}</h2>
          {canWrite && (
            <button type="button" className="primary" onClick={startNew}>
              {t.campaigns.new}
            </button>
          )}
        </div>
        {(items.length > 0 || showArchived) && (
          <label className="check small">
            <input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)} />
            {t.campaigns.showArchived}
          </label>
        )}
        {items.length > SHOW_FIRST && (
          <input
            className="templates-search"
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={t.campaigns.search}
            aria-label={t.campaigns.search}
          />
        )}
        {items.length === 0 && <p className="muted">{t.campaigns.none}</p>}
        {items.length > 0 && shown.length === 0 && (
          <p className="muted" role="status">
            {t.campaigns.noMatch}
          </p>
        )}
        {openItems.length > 0 && (
          <>
            <h3 className="list-group-title">
              {t.campaigns.groupOpen} <span className="muted">({openItems.length})</span>
            </h3>
            <ul className="post-items camp-items">{openItems.map(campaignItem)}</ul>
          </>
        )}
        {doneItems.length > 0 && (
          <>
            <h3 className="list-group-title">
              {t.campaigns.groupDone} <span className="muted">({doneItems.length})</span>
            </h3>
            <ul className="post-items camp-items" id="done-campaigns">
              {(allDone ? doneItems : doneItems.slice(0, SHOW_FIRST)).map(campaignItem)}
            </ul>
            <ShowMore total={doneItems.length} expanded={allDone} onToggle={() => setAllDone((v) => !v)} controls="done-campaigns" />
          </>
        )}
      </section>

      {!selected && !creating ? (
        <section className="card posts-editor placeholder-card">
          <p className="muted">{items.length === 0 ? t.campaigns.none : t.campaigns.pick}</p>
          {msg.error && <p className="error" role="alert">{msg.error}</p>}
          {msg.ok && <p className="ok" role="status">{msg.ok}</p>}
        </section>
      ) : (
      <section className="card posts-editor">
        <h2>{selected ? t.campaigns.edit : t.campaigns.new}</h2>
        {selected &&
          selected.end_date &&
          selected.end_date < new Date().toISOString().slice(0, 10) &&
          (selected.status === 'planned' || selected.status === 'active') && (
            <p className="banner" role="status">
              {t.campaigns.ended(fmtDate(selected.end_date))}{' '}
              {canWrite && (
                <button
                  type="button"
                  className="link"
                  disabled={busy}
                  onClick={() =>
                    void run(
                      () => updateCampaign(wsId, selected.id, { ...fromCampaign(selected), status: 'completed' }),
                      t.campaigns.saved,
                    )
                  }
                >
                  {t.campaigns.markCompleted}
                </button>
              )}
            </p>
          )}
        {selected && (
          <div className="tabs" role="tablist" aria-label={t.campaigns.edit}>
            {(['posts', 'details'] as const).map((id) => (
              <button
                key={id}
                type="button"
                role="tab"
                id={`camp-tab-${id}`}
                aria-selected={detailTab === id}
                aria-controls={`camp-panel-${id}`}
                tabIndex={detailTab === id ? 0 : -1}
                onClick={() => setDetailTab(id)}
                onKeyDown={onTabKey}
              >
                {id === 'posts' ? t.campaigns.tabPosts : t.campaigns.tabDetails}
                {id === 'posts' && <span className="tab-count"> ({total(selected)})</span>}
              </button>
            ))}
          </div>
        )}
        <div
          role={selected ? 'tabpanel' : undefined}
          id="camp-panel-details"
          aria-labelledby={selected ? 'camp-tab-details' : undefined}
          hidden={!!selected && detailTab !== 'details'}
        >
        <div className="form wide">
          <label>
            {t.campaigns.name}
            <input
              dir="auto"
              maxLength={200}
              value={form.name}
              disabled={!editable}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
            />
          </label>
          <label>
            {t.campaigns.goal}
            <textarea
              dir="auto"
              rows={2}
              maxLength={1000}
              value={form.goal ?? ''}
              disabled={!editable}
              onChange={(e) => setForm({ ...form, goal: e.target.value })}
            />
          </label>
          <label>
            {t.campaigns.audience}
            <input
              dir="auto"
              maxLength={1000}
              value={form.audience ?? ''}
              disabled={!editable}
              onChange={(e) => setForm({ ...form, audience: e.target.value })}
            />
          </label>
          <label>
            {t.campaigns.audienceSelect}
            <select
              value={form.audience_id ?? ''}
              disabled={!editable || audiences.length === 0}
              onChange={(e) => setForm({ ...form, audience_id: e.target.value || null })}
            >
              <option value="">{audiences.length === 0 ? t.posts.noAudiencesOption : t.posts.noAudience}</option>
              {audiences.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.code} · {a.name} ({a.time_zone})
                </option>
              ))}
            </select>
            {audiences.length === 0 ? (
              editable && (
                <span className="muted small">
                  {t.posts.noAudiencesYet}{' '}
                  {onOpenAudiences && (
                    <button type="button" className="link" onClick={onOpenAudiences}>
                      {t.posts.setUpAudiences}
                    </button>
                  )}
                </span>
              )
            ) : (
              <span className="muted small">{t.campaigns.audienceHint}</span>
            )}
          </label>
          <div className="row-fields">
            <label>
              {t.campaigns.start}
              <DateInput
                label={t.campaigns.start}
                value={form.start_date}
                disabled={!editable}
                onChange={(v) => setForm({ ...form, start_date: v })}
              />
            </label>
            <label>
              {t.campaigns.end}
              <DateInput
                label={t.campaigns.end}
                value={form.end_date}
                min={form.start_date ?? undefined}
                disabled={!editable}
                onChange={(v) => setForm({ ...form, end_date: v })}
              />
            </label>
            <label>
              {t.campaigns.status}
              <select
                value={form.status}
                disabled={!editable}
                onChange={(e) => setForm({ ...form, status: e.target.value as CampaignStatus })}
              >
                {STATUSES.map((s) => (
                  <option key={s} value={s}>
                    {t.campaigns.statuses[s]}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <label>
            {t.campaigns.tags}
            <input
              dir="auto"
              value={tagsText}
              placeholder={t.campaigns.tagsHint}
              disabled={!editable}
              onChange={(e) => setTagsText(e.target.value)}
            />
          </label>
          <div className="color-row" role="radiogroup" aria-label={t.campaigns.color}>
            <span className="small">{t.campaigns.color}</span>
            {COLORS.map((c) => (
              <button
                key={c}
                type="button"
                role="radio"
                aria-checked={form.color === c}
                aria-label={t.campaigns.colorNames[c] ?? c}
                className={form.color === c ? 'swatch active' : 'swatch'}
                style={{ background: c }}
                disabled={!editable}
                onClick={() => setForm({ ...form, color: c })}
              />
            ))}
          </div>
        </div>

        {canWrite && (
          <div className="actions">
            <button type="button" className="primary" disabled={busy} onClick={save}>
              {t.campaigns.save}
            </button>
            {selected && total(selected) === 0 && (
              <button
                type="button"
                className="link danger"
                disabled={busy}
                onClick={async () => {
                  if (await askConfirm(t.campaigns.confirmDelete, { confirmLabel: t.campaigns.delete, danger: true })) {
                    void run(async () => {
                      await deleteCampaign(wsId, selected.id);
                      startNew();
                    }, t.campaigns.deleted);
                  }
                }}
              >
                {t.campaigns.delete}
              </button>
            )}
          </div>
        )}


        </div>

        {selected && (
          <div role="tabpanel" id="camp-panel-posts" aria-labelledby="camp-tab-posts" hidden={detailTab !== 'posts'}>
            <div className="summary-chips">
              {(Object.entries(selected.post_counts) as [PostStatus, number][]).map(([st, n]) => (
                <span key={st} className={`status status-${st}`}>
                  {t.posts.statuses[st]}: {n}
                </span>
              ))}
              {total(selected) === 0 && <span className="muted small">{t.campaigns.noPosts}</span>}
            </div>
            <ul className="camp-posts" id="camp-post-list" hidden={posts.length === 0}>
              {(allPosts ? posts : posts.slice(0, SHOW_FIRST)).map((p) => (
                <li key={p.id}>
                  <button type="button" className="camp-post" onClick={() => onOpenPost(p.id)}>
                    <span className={`status status-${p.status}`}>{t.posts.statuses[p.status]}</span>
                    <span className="post-snippet" dir="auto">
                      {truncateCodePoints(p.body, 90)}
                    </span>
                    {(p.published_at ?? p.scheduled_at) && (
                      <span className="muted small post-when">{formatDate((p.published_at ?? p.scheduled_at)!)}</span>
                    )}
                  </button>
                </li>
              ))}
            </ul>
            <ShowMore total={posts.length} expanded={allPosts} onToggle={() => setAllPosts((v) => !v)} controls="camp-post-list" />
            <LoadMore
              hasMore={postPages.hasMore}
              busy={postPages.loadingMore}
              onClick={() => {
                setAllPosts(true);
                void postPages.loadMore();
              }}
            />
            <p className="muted small">{t.campaigns.assignHint}</p>
          </div>
        )}
        {msg.error && <p className="error" role="alert">{msg.error}</p>}
        {msg.ok && <p className="ok" role="status">{msg.ok}</p>}
      </section>
      )}
    </div>
  );
}
