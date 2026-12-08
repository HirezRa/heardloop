import { useEffect, useId, useMemo, useRef, useState } from 'react';
import {
  ApiError,
  createPost,
  deletePost,
  promoteIdea,
  updatePost,
  type LinkedInAccount,
  type Post,
} from './api';
import { askConfirm } from './dialogs';
import { formatDateTime } from './dates';
import { t } from './i18n';
import {
  createIdeaPayload,
  filterIdeas,
  ideaItems,
  ideaSuggestions,
  isIdeaDirty,
} from './ideas';
import { displaySnippet } from './postText';
import ShowMore, { SHOW_FIRST } from './ShowMore';

function errorText(err: unknown): string {
  if (err instanceof ApiError) {
    const known = (t.errors as Record<string, string>)[err.detail];
    if (known) return known;
    if (err.detail.startsWith('invalid_transition')) return t.posts.invalidTransition;
    if (err.status === 422) return t.errors.invalid;
  }
  return t.errors.generic;
}

export default function IdeasTab({
  workspaceId,
  items,
  accounts,
  timeZone,
  canWrite,
  focusCapture,
  onChanged,
  onPromoted,
}: {
  workspaceId: string;
  items: Post[];
  accounts: LinkedInAccount[];
  timeZone: string;
  canWrite: boolean;
  focusCapture: boolean;
  onChanged: () => void;
  onPromoted: (draft: Post) => void;
}) {
  const ideas = useMemo(() => ideaItems(items), [items]);
  const suggestions = useMemo(() => ideaSuggestions(ideas), [ideas]);
  const active = useMemo(() => accounts.filter((a) => a.status === 'active'), [accounts]);

  const [body, setBody] = useState('');
  const [topic, setTopic] = useState('');
  const [format, setFormat] = useState('');
  const [search, setSearch] = useState('');
  const [topicFilter, setTopicFilter] = useState('');
  const [formatFilter, setFormatFilter] = useState('');
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok?: string; error?: string }>({});
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editBody, setEditBody] = useState('');
  const [editTopic, setEditTopic] = useState('');
  const [editFormat, setEditFormat] = useState('');
  const [promoteId, setPromoteId] = useState<string | null>(null);
  const [promoteAccount, setPromoteAccount] = useState('');
  const [showAll, setShowAll] = useState(false);

  const captureRef = useRef<HTMLTextAreaElement>(null);
  const topicListId = useId();
  const formatListId = useId();

  useEffect(() => {
    if (focusCapture) {
      requestAnimationFrame(() => captureRef.current?.focus());
    }
  }, [focusCapture]);

  const shown = useMemo(
    () => filterIdeas(ideas, search, topicFilter, formatFilter),
    [ideas, search, topicFilter, formatFilter],
  );
  const visible = showAll ? shown : shown.slice(0, SHOW_FIRST);

  async function addIdea() {
    const text = body.trim();
    if (!text) {
      setMsg({ error: t.posts.ideaBodyRequired });
      return;
    }
    setBusy(true);
    setMsg({});
    try {
      await createPost(workspaceId, createIdeaPayload({ body: text, idea_topic: topic, idea_format: format }));
      setBody('');
      setTopic('');
      setFormat('');
      setMsg({ ok: t.posts.ideaAdded });
      onChanged();
      captureRef.current?.focus();
    } catch (err) {
      setMsg({ error: errorText(err) });
    } finally {
      setBusy(false);
    }
  }

  function startEdit(p: Post) {
    setEditingId(p.id);
    setEditBody(p.body);
    setEditTopic(p.idea_topic ?? '');
    setEditFormat(p.idea_format ?? '');
    setMsg({});
  }

  async function saveEdit(p: Post) {
    if (!editBody.trim()) {
      setMsg({ error: t.posts.ideaBodyRequired });
      return;
    }
    if (
      !isIdeaDirty(p, { body: editBody, idea_topic: editTopic, idea_format: editFormat })
    ) {
      setEditingId(null);
      return;
    }
    setBusy(true);
    setMsg({});
    try {
      await updatePost(workspaceId, p.id, {
        body: editBody,
        idea_topic: editTopic.trim() || null,
        idea_format: editFormat.trim() || null,
      });
      setEditingId(null);
      setMsg({ ok: t.posts.saved });
      onChanged();
    } catch (err) {
      setMsg({ error: errorText(err) });
    } finally {
      setBusy(false);
    }
  }

  async function remove(p: Post) {
    if (!(await askConfirm(t.posts.confirmDeleteIdea, { confirmLabel: t.posts.delete, danger: true }))) {
      return;
    }
    setBusy(true);
    setMsg({});
    try {
      await deletePost(workspaceId, p.id);
      setMsg({ ok: t.posts.deleted });
      onChanged();
    } catch (err) {
      setMsg({ error: errorText(err) });
    } finally {
      setBusy(false);
    }
  }

  async function doPromote(p: Post, accountId: string | null) {
    setBusy(true);
    setMsg({});
    try {
      const draft = await promoteIdea(workspaceId, p.id, accountId);
      setPromoteId(null);
      setMsg({ ok: t.posts.ideaPromoted });
      onChanged();
      onPromoted(draft);
    } catch (err) {
      setMsg({ error: errorText(err) });
    } finally {
      setBusy(false);
    }
  }

  function requestPromote(p: Post) {
    if (active.length === 0) {
      setMsg({ error: t.posts.noActiveAccount });
      return;
    }
    if (p.account_id || active.length === 1) {
      void doPromote(p, p.account_id ?? active[0].id);
      return;
    }
    setPromoteId(p.id);
    setPromoteAccount(active[0]?.id ?? '');
  }

  return (
    <section className="card ideas-tab" role="tabpanel" id="posts-panel-ideas" aria-labelledby="posts-tab-ideas">
      <h2 className="visually-hidden">{t.posts.ideasTab}</h2>
      {canWrite && (
        <div className="idea-capture">
          <label>
            {t.posts.ideaCaptureLabel}
            <textarea
              ref={captureRef}
              rows={3}
              maxLength={3000}
              value={body}
              disabled={busy}
              placeholder={t.posts.ideaCapturePlaceholder}
              onChange={(e) => setBody(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
                  e.preventDefault();
                  void addIdea();
                }
              }}
            />
          </label>
          <div className="idea-capture-meta">
            <label>
              {t.posts.ideaTopic}
              <input
                type="text"
                list={topicListId}
                maxLength={80}
                value={topic}
                disabled={busy}
                placeholder={t.posts.ideaTopicPlaceholder}
                onChange={(e) => setTopic(e.target.value)}
              />
              <datalist id={topicListId}>
                {suggestions.topics.map((x) => (
                  <option key={x} value={x} />
                ))}
              </datalist>
            </label>
            <label>
              {t.posts.ideaFormat}
              <input
                type="text"
                list={formatListId}
                maxLength={64}
                value={format}
                disabled={busy}
                placeholder={t.posts.ideaFormatPlaceholder}
                onChange={(e) => setFormat(e.target.value)}
              />
              <datalist id={formatListId}>
                {suggestions.formats.map((x) => (
                  <option key={x} value={x} />
                ))}
              </datalist>
            </label>
            <button type="button" className="primary" disabled={busy || !body.trim()} onClick={() => void addIdea()}>
              {t.posts.ideaAdd}
            </button>
          </div>
          <p className="muted small">{t.posts.ideaCaptureHint}</p>
        </div>
      )}

      {msg.error && (
        <p className="error" role="alert">
          {msg.error}
        </p>
      )}
      {msg.ok && (
        <p className="ok" role="status">
          {msg.ok}
        </p>
      )}

      {ideas.length > 0 && (
        <div className="list-filters">
          <input
            className="templates-search"
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={t.posts.ideaSearch}
            aria-label={t.posts.ideaSearch}
          />
          <select
            value={topicFilter}
            onChange={(e) => setTopicFilter(e.target.value)}
            aria-label={t.posts.ideaTopic}
          >
            <option value="">{t.posts.ideaAllTopics}</option>
            {suggestions.topics.map((x) => (
              <option key={x} value={x}>
                {x}
              </option>
            ))}
          </select>
          <select
            value={formatFilter}
            onChange={(e) => setFormatFilter(e.target.value)}
            aria-label={t.posts.ideaFormat}
          >
            <option value="">{t.posts.ideaAllFormats}</option>
            {suggestions.formats.map((x) => (
              <option key={x} value={x}>
                {x}
              </option>
            ))}
          </select>
        </div>
      )}

      {ideas.length === 0 && (
        <p className="muted" role="status">
          {t.posts.ideasEmpty}
        </p>
      )}
      {ideas.length > 0 && shown.length === 0 && (
        <p className="muted" role="status">
          {t.posts.noMatch}
        </p>
      )}

      <ul className="post-items idea-items" id="ideas-list">
        {visible.map((p) => (
          <li key={p.id} className="idea-card">
            {editingId === p.id ? (
              <div className="idea-edit">
                <textarea
                  rows={4}
                  maxLength={3000}
                  value={editBody}
                  disabled={busy}
                  onChange={(e) => setEditBody(e.target.value)}
                />
                <div className="idea-capture-meta">
                  <label>
                    {t.posts.ideaTopic}
                    <input
                      type="text"
                      maxLength={80}
                      value={editTopic}
                      disabled={busy}
                      onChange={(e) => setEditTopic(e.target.value)}
                    />
                  </label>
                  <label>
                    {t.posts.ideaFormat}
                    <input
                      type="text"
                      maxLength={64}
                      value={editFormat}
                      disabled={busy}
                      onChange={(e) => setEditFormat(e.target.value)}
                    />
                  </label>
                </div>
                <div className="actions">
                  <button type="button" className="primary" disabled={busy} onClick={() => void saveEdit(p)}>
                    {t.posts.save}
                  </button>
                  <button type="button" disabled={busy} onClick={() => setEditingId(null)}>
                    {t.posts.close}
                  </button>
                </div>
              </div>
            ) : (
              <>
                <div className="post-tags">
                  <span className="status status-idea">{t.posts.statuses.idea}</span>
                  {p.idea_topic && <span className="badge">{p.idea_topic}</span>}
                  {p.idea_format && <span className="badge">{p.idea_format}</span>}
                  <span className="muted small">{formatDateTime(new Date(p.created_at), timeZone)}</span>
                </div>
                <p className="post-snippet" dir="auto">
                  {displaySnippet(p.body, false).text}
                </p>
                {canWrite && (
                  <div className="actions">
                    <button type="button" className="primary" disabled={busy} onClick={() => requestPromote(p)}>
                      {t.posts.promote}
                    </button>
                    <button type="button" disabled={busy} onClick={() => startEdit(p)}>
                      {t.posts.ideaEdit}
                    </button>
                    <button type="button" className="link danger" disabled={busy} onClick={() => void remove(p)}>
                      {t.posts.delete}
                    </button>
                  </div>
                )}
                {promoteId === p.id && (
                  <div className="idea-promote-pick">
                    <label>
                      {t.posts.account}
                      <select
                        value={promoteAccount}
                        disabled={busy}
                        onChange={(e) => setPromoteAccount(e.target.value)}
                      >
                        {active.map((a) => (
                          <option key={a.id} value={a.id}>
                            {a.display_name}
                          </option>
                        ))}
                      </select>
                    </label>
                    <div className="actions">
                      <button
                        type="button"
                        className="primary"
                        disabled={busy || !promoteAccount}
                        onClick={() => void doPromote(p, promoteAccount)}
                      >
                        {t.posts.promote}
                      </button>
                      <button type="button" disabled={busy} onClick={() => setPromoteId(null)}>
                        {t.posts.close}
                      </button>
                    </div>
                  </div>
                )}
              </>
            )}
          </li>
        ))}
      </ul>
      <ShowMore
        total={shown.length}
        expanded={showAll}
        onToggle={() => setShowAll((v) => !v)}
        controls="ideas-list"
      />
    </section>
  );
}
