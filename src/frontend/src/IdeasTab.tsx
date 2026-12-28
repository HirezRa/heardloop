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
import DraftFromIdea, { type IdeaDraft } from './DraftFromIdea';
import { formatDateTime } from './dates';
import Icon from './Icon';
import { t } from './i18n';
import {
  createIdeaPayload,
  filterIdeas,
  ideaActionAria,
  ideaCaptureError,
  ideaFiltersActive,
  ideaItems,
  ideaSuggestions,
  isIdeaDirty,
  showIdeaFilterRow,
} from './ideas';
import { displaySnippet } from './postText';
import LoadMore from './LoadMore';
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

function IdeaBody({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  const [overflows, setOverflows] = useState(false);
  const bodyId = useId();
  const textRef = useRef<HTMLParagraphElement>(null);

  useEffect(() => {
    setOpen(false);
  }, [text]);

  useEffect(() => {
    const el = textRef.current;
    if (!el || open) return;
    setOverflows(el.scrollHeight > el.clientHeight + 1);
  }, [text, open]);

  return (
    <div className="idea-body">
      <p
        id={bodyId}
        ref={textRef}
        className={open ? 'idea-text' : 'idea-text idea-text-clamp'}
        dir="auto"
      >
        {text}
      </p>
      {!open && overflows && (
        <button
          type="button"
          className="link small idea-see-more"
          aria-expanded={false}
          aria-controls={bodyId}
          onClick={() => setOpen(true)}
        >
          {t.posts.seeMore}
        </button>
      )}
    </div>
  );
}

export default function IdeasTab({
  workspaceId,
  items,
  paging,
  total,
  accounts,
  timeZone,
  canWrite,
  aiOn,
  isOwner,
  focusCapture,
  onChanged,
  onPromoted,
}: {
  workspaceId: string;
  items: Post[];
  paging: { hasMore: boolean; loadingMore: boolean; loadMore: () => Promise<void> };
  total: number;
  accounts: LinkedInAccount[];
  timeZone: string;
  canWrite: boolean;
  aiOn: boolean;
  isOwner: boolean;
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
  const captureId = useId();
  const topicId = useId();
  const formatId = useId();
  const captureErrId = useId();
  const topicListId = useId();
  const formatListId = useId();
  const editBodyId = useId();
  const editTopicId = useId();
  const editFormatId = useId();

  useEffect(() => {
    if (focusCapture) {
      requestAnimationFrame(() => captureRef.current?.focus());
    }
  }, [focusCapture]);

  useEffect(() => {
    if (ideas.length === 0 && canWrite) {
      requestAnimationFrame(() => captureRef.current?.focus());
    }
  }, [ideas.length, canWrite]);

  // shortcut: filters only the ideas already loaded (pages of 100), move search/topic/format to the API when idea lists grow past that.
  const shown = useMemo(
    () => filterIdeas(ideas, search, topicFilter, formatFilter),
    [ideas, search, topicFilter, formatFilter],
  );
  const visible = showAll ? shown : shown.slice(0, SHOW_FIRST);
  const filtersOn = ideaFiltersActive(search, topicFilter, formatFilter);
  const showFilters = showIdeaFilterRow(ideas.length);
  const showTopicSelect = suggestions.topics.length > 0;
  const showFormatSelect = suggestions.formats.length > 0;
  const captureError = msg.error === t.posts.ideaBodyRequired ? msg.error : null;

  async function addIdea() {
    const missing = ideaCaptureError(body, t.posts.ideaBodyRequired);
    if (missing) {
      setMsg({ error: missing });
      captureRef.current?.focus();
      return;
    }
    setBusy(true);
    setMsg({});
    try {
      await createPost(workspaceId, createIdeaPayload({ body: body.trim(), idea_topic: topic, idea_format: format }));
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
    const missing = ideaCaptureError(editBody, t.posts.ideaBodyRequired);
    if (missing) {
      setMsg({ error: missing });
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

  /** Ask before write (#83): the draft is a new post; the idea stays in Ideas. */
  async function createFromIdea(p: Post, d: IdeaDraft): Promise<string | void> {
    const accountId = p.account_id ?? active[0]?.id;
    if (!accountId) return t.posts.noActiveAccount;
    const draft = await createPost(workspaceId, { account_id: accountId, body: d.text });
    setMsg({ ok: t.draftIdea.created });
    onChanged();
    onPromoted(draft);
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

  function resetFilters() {
    setSearch('');
    setTopicFilter('');
    setFormatFilter('');
  }

  return (
    <section className="card ideas-tab" role="tabpanel" id="posts-panel-ideas" aria-labelledby="posts-tab-ideas">
      <h2 className="visually-hidden">{t.posts.ideasTab}</h2>
      {canWrite && (
        <div className="idea-capture">
          <label htmlFor={captureId}>
            {t.posts.ideaCaptureLabel}
            <textarea
              id={captureId}
              ref={captureRef}
              className="idea-capture-body"
              rows={2}
              maxLength={3000}
              value={body}
              disabled={busy}
              placeholder={t.posts.ideaCapturePlaceholder}
              aria-invalid={!!captureError}
              aria-describedby={captureError ? captureErrId : undefined}
              onChange={(e) => {
                setBody(e.target.value);
                if (msg.error === t.posts.ideaBodyRequired) setMsg({});
              }}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
                  e.preventDefault();
                  void addIdea();
                }
              }}
            />
          </label>
          <div className="idea-capture-meta">
            <label htmlFor={topicId}>
              {t.posts.ideaTopic}
              <input
                id={topicId}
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
            <label htmlFor={formatId}>
              {t.posts.ideaFormat}
              <input
                id={formatId}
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
            <button type="button" className="primary idea-add-btn" disabled={busy} onClick={() => void addIdea()}>
              <Icon name="plus" size={16} />
              {t.posts.ideaAdd}
            </button>
          </div>
          {captureError && (
            <p id={captureErrId} className="error" role="alert">
              {captureError}
            </p>
          )}
          <p className="muted small">{t.posts.ideaCaptureHint}</p>
        </div>
      )}

      {msg.error && msg.error !== t.posts.ideaBodyRequired && (
        <p className="error" role="alert">
          {msg.error}
        </p>
      )}
      {msg.ok && (
        <p className="ok" role="status">
          {msg.ok}
        </p>
      )}

      {showFilters && (
        <div className="list-filters idea-filters">
          <input
            className="templates-search"
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={t.posts.ideaSearch}
            aria-label={t.posts.ideaSearch}
          />
          {showTopicSelect && (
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
          )}
          {showFormatSelect && (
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
          )}
          {filtersOn && (
            <button type="button" className="link small idea-filters-reset" onClick={resetFilters}>
              {t.posts.ideaResetFilters}
            </button>
          )}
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

      <ul className="idea-items" id="ideas-list">
        {visible.map((p) => {
          const snippet = displaySnippet(p.body, false).text;
          return (
            <li key={p.id} className="idea-card">
              {editingId === p.id ? (
                <div className="idea-edit">
                  <label htmlFor={`${editBodyId}-${p.id}`}>
                    {t.posts.ideaCaptureLabel}
                    <textarea
                      id={`${editBodyId}-${p.id}`}
                      rows={4}
                      maxLength={3000}
                      value={editBody}
                      disabled={busy}
                      onChange={(e) => setEditBody(e.target.value)}
                    />
                  </label>
                  <div className="idea-capture-meta">
                    <label htmlFor={`${editTopicId}-${p.id}`}>
                      {t.posts.ideaTopic}
                      <input
                        id={`${editTopicId}-${p.id}`}
                        type="text"
                        maxLength={80}
                        value={editTopic}
                        disabled={busy}
                        onChange={(e) => setEditTopic(e.target.value)}
                      />
                    </label>
                    <label htmlFor={`${editFormatId}-${p.id}`}>
                      {t.posts.ideaFormat}
                      <input
                        id={`${editFormatId}-${p.id}`}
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
                  <IdeaBody text={snippet} />
                  <div className="idea-meta muted small">
                    {p.idea_topic && <span className="badge">{p.idea_topic}</span>}
                    {p.idea_format && <span className="badge">{p.idea_format}</span>}
                    <time dateTime={p.created_at}>{formatDateTime(new Date(p.created_at), timeZone)}</time>
                  </div>
                  {canWrite && (
                    <div className="actions idea-card-actions">
                      <button
                        type="button"
                        disabled={busy}
                        aria-label={ideaActionAria(t.posts.promote, p.body)}
                        onClick={() => requestPromote(p)}
                      >
                        <Icon name="arrow" size={16} />
                        {t.posts.promote}
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        aria-label={ideaActionAria(t.posts.ideaEdit, p.body)}
                        onClick={() => startEdit(p)}
                      >
                        {t.posts.ideaEdit}
                      </button>
                      <button
                        type="button"
                        className="danger-btn"
                        disabled={busy}
                        aria-label={ideaActionAria(t.posts.delete, p.body)}
                        onClick={() => void remove(p)}
                      >
                        {t.posts.delete}
                      </button>
                    </div>
                  )}
                  {canWrite && (
                    <DraftFromIdea
                      workspaceId={workspaceId}
                      idea={p.body}
                      aiOn={aiOn}
                      isOwner={isOwner}
                      disabled={busy}
                      useLabel={t.draftIdea.createDraft}
                      onUse={(d) => createFromIdea(p, d)}
                    />
                  )}
                  {promoteId === p.id && (
                    <div className="idea-promote-pick">
                      <label htmlFor={`promote-account-${p.id}`}>
                        {t.posts.account}
                        <select
                          id={`promote-account-${p.id}`}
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
          );
        })}
      </ul>
      <ShowMore
        total={shown.length}
        expanded={showAll}
        onToggle={() => setShowAll((v) => !v)}
        controls="ideas-list"
      />
      <LoadMore
        hasMore={paging.hasMore}
        busy={paging.loadingMore}
        onClick={() => {
          setShowAll(true);
          void paging.loadMore();
        }}
        loaded={ideas.length}
        total={total}
      />
    </section>
  );
}
