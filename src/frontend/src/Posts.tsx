import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import {
  ApiError,
  createPost,
  deletePost,
  getPost,
  getSettings,
  getVoiceProfile,
  listAccounts,
  listAudiences,
  listCampaigns,
  countPosts,
  POST_SEARCH_MAX,
  listPostVersions,
  listTemplates,
  getBestTimes,
  postAction,
  promoteIdea,
  repurposePost,
  rejectPost,
  restorePostVersion,
  savePostAsTemplate,
  schedulePost,
  updatePost,
  uploadMedia,
  useTemplate,
  MAX_IMAGE_BYTES,
  MAX_VIDEO_BYTES,
  MIN_VIDEO_BYTES,
  type Audience,
  type Campaign,
  type LinkCard,
  type LinkedInAccount,
  type Me,
  type Post,
  type PostStatus,
  type PostTemplate,
  type PostVersion,
  type RepurposeMode,
} from './api';
import { t } from './i18n';
import { publishErrorReasonLabel, publishErrorText } from './publishErrors';
import { DateTimeInput } from './DateInputs';
import { COMMON_TIMES } from './TimePicker';
import { diffWords } from './diff';
import EditorToolbar from './EditorToolbar';
import LinkCardEditor from './LinkCardEditor';
import HashtagPicker from './HashtagPicker';
import AiAssistant from './AiAssistant';
import BestTimes, { shiftZone } from './BestTimes';
import LinkImport from './LinkImport';
import MetricsPanel from './MetricsPanel';
import { countCharacters, styledRatio, utf16Length } from './unicodeFormat';
import { formatDateTime } from './dates';
import { displaySnippet, isImported } from './postText';
import { confirmDiscard, replaceUrl, sectionUrl, setUnsaved } from './nav';
import Icon from './Icon';
import { truncateCodePoints } from './textCut';
import { askConfirm, askText } from './dialogs';
import ShowMore, { SHOW_FIRST } from './ShowMore';
import LoadMore from './LoadMore';
import { groupTotals, searchTerm, tabCountsOf, type StatusCounts } from './postPages';
import { usePostPages } from './usePostPages';
import PrePublishChecklist from './PrePublishChecklist';
import { SEE_MORE_AT } from './prePublish';
import IdeasTab from './IdeasTab';
import DraftFromIdea from './DraftFromIdea';
import HookIdeas from './HookIdeas';
import { isIdeaDirty, type PostsView } from './ideas';
import { currentMembership } from './workspace';

const MAX_CHARS = 3000;
const PLACEHOLDER_RE = /\{\{([A-Za-z0-9_\u058f-\u05ff]{1,32})\}\}/g;

function leftoverPlaceholders(body: string): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const m of body.matchAll(PLACEHOLDER_RE)) {
    if (!seen.has(m[1])) {
      seen.add(m[1]);
      out.push(m[1]);
    }
  }
  return out;
}

type Draft = {
  account_id: string;
  body: string;
  media: { id: string; url: string; mime_type?: string }[];
  link: LinkCard | null;
  idea_topic: string;
  idea_format: string;
  as_idea: boolean;
};

const emptyDraft = (accountId = ''): Draft => ({
  account_id: accountId,
  body: '',
  media: [],
  link: null,
  idea_topic: '',
  idea_format: '',
  as_idea: false,
});

function draftFromPost(p: Post): Draft {
  return {
    account_id: p.account_id ?? '',
    body: p.body,
    media: p.media,
    link: p.link,
    idea_topic: p.idea_topic ?? '',
    idea_format: p.idea_format ?? '',
    as_idea: p.status === 'idea',
  };
}

const mediaKey = (m: { id: string }[]) => m.map((x) => x.id).join(',');
const linkKey = (l: LinkCard | null) => (l ? `${l.url}|${l.title}|${l.description ?? ''}` : '');

/** The editor holds changes the server does not have (a new post counts once it has text). */
function isDraftDirty(selected: Post | null, draft: Draft): boolean {
  // Ideas: opening "new idea" alone is not dirty; only text/topic/format edits count (prompt 56).
  if (selected?.status === 'idea' || (!selected && draft.as_idea)) {
    return isIdeaDirty(selected, draft);
  }
  return selected
    ? draft.body !== selected.body ||
        draft.account_id !== (selected.account_id ?? '') ||
        mediaKey(draft.media) !== mediaKey(selected.media) ||
        linkKey(draft.link) !== linkKey(selected.link)
    : !!draft.body;
}

function errorText(err: unknown): string {
  if (err instanceof ApiError) {
    const known = (t.errors as Record<string, string>)[err.detail];
    if (known) return known;
    if (err.detail.startsWith('invalid_transition')) return t.posts.invalidTransition;
    if (err.status === 422) return t.errors.invalid;
  }
  return t.errors.generic;
}

/** "Next full hour" as YYYY-MM-DDTHH:mm in the workspace time zone (the server interprets it there). */
function defaultScheduleValue(timeZone: string): string {
  const next = new Date(Date.now() + 60 * 60 * 1000);
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat('en-CA', {
      timeZone,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      hourCycle: 'h23',
    })
      .formatToParts(next)
      .map((p) => [p.type, p.value]),
  );
  return `${parts.year}-${parts.month}-${parts.day}T${parts.hour}:00`;
}

/** An absolute time as YYYY-MM-DDTHH:mm in the workspace time zone (for datetime-local inputs). */
function toLocalInput(value: string, timeZone: string): string {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat('en-CA', {
      timeZone,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hourCycle: 'h23',
    })
      .formatToParts(new Date(value))
      .map((p) => [p.type, p.value]),
  );
  return `${parts.year}-${parts.month}-${parts.day}T${parts.hour}:${parts.minute}`;
}

function hostOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, '');
  } catch {
    return url;
  }
}

const URL_RE = /(https?:\/\/[^\s<>()]+[^\s<>().,;:!?'"])/g;

/** Plain text with URLs shown as links, the way LinkedIn renders them (text itself is never HTML). */
function Linkified({ text }: { text: string }) {
  const parts = text.split(URL_RE);
  return (
    <>
      {parts.map((part, i) =>
        i % 2 === 1 ? (
          <a key={i} href={part} target="_blank" rel="noopener noreferrer nofollow" dir="ltr">
            {part}
          </a>
        ) : (
          <span key={i}>{part}</span>
        ),
      )}
    </>
  );
}

type PreviewMedia = { url: string; mime_type?: string } | undefined;

function Preview({
  name,
  body,
  media,
  link,
  expanded,
  imported,
}: {
  name: string;
  body: string;
  media?: PreviewMedia;
  link?: LinkCard | null;
  expanded?: boolean;
  imported?: boolean;
}) {
  const [open, setOpen] = useState(!!expanded);
  const chars = Array.from(body);
  const long = chars.length > SEE_MORE_AT;
  const shown = open || !long ? body : chars.slice(0, SEE_MORE_AT).join('').trimEnd();
  const isVideo = !!media?.mime_type?.startsWith('video/');
  const imageUrl = media && !isVideo ? media.url : undefined;
  return (
    <div className="li-preview" aria-label={t.posts.preview}>
      <div className="li-head">
        <div className="li-avatar" aria-hidden="true">
          {(name || '?').slice(0, 1).toUpperCase()}
        </div>
        <div>
          <div className="li-name">{name || t.posts.noAccount}</div>
          <div className="muted small">{t.posts.previewMeta}</div>
        </div>
      </div>
      <div className="li-body" dir="auto">
        {shown ? (
          <Linkified text={shown} />
        ) : (
          <span className="muted">{imported ? t.posts.importedPlaceholder : t.posts.emptyPreview}</span>
        )}
        {long && !open && (
          <>
            {'… '}
            <button type="button" className="link" onClick={() => setOpen(true)}>
              {t.posts.seeMore}
            </button>
          </>
        )}
      </div>
      {link ? (
        <div className="li-card">
          {imageUrl && <img className="li-card-img" src={imageUrl} alt="" />}
          <div className="li-card-text">
            <div className="li-card-title" dir="auto">
              {link.title || t.linkCard.untitled}
            </div>
            {link.description && (
              <div className="muted small li-card-desc" dir="auto">
                {link.description}
              </div>
            )}
            <div className="muted small" dir="ltr">
              {hostOf(link.url)}
            </div>
          </div>
        </div>
      ) : isVideo && media ? (
        <video className="li-video" src={media.url} controls preload="metadata" />
      ) : (
        imageUrl && <img className="li-image" src={imageUrl} alt="" />
      )}
    </div>
  );
}

/** The post as it will look in the feed, in a native dialog (focus trap and Escape come for free). */
function FullPreview({
  onClose,
  ...props
}: {
  onClose: () => void;
  name: string;
  body: string;
  media?: PreviewMedia;
  link?: LinkCard | null;
  imported?: boolean;
}) {
  const [width, setWidth] = useState<'desktop' | 'mobile'>('desktop');
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const opener = document.activeElement as HTMLElement | null;
    el.showModal();
    document.body.style.overflow = 'hidden';
    return () => {
      document.body.style.overflow = '';
      opener?.focus?.();
    };
  }, []);
  return (
    <dialog
      ref={ref}
      className="modal"
      aria-label={t.posts.fullPreview}
      onClose={onClose}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose(); // backdrop click
      }}
    >
      <div className="row-between">
        <div className="segmented" role="group" aria-label={t.posts.previewWidth}>
          {(['desktop', 'mobile'] as const).map((w) => (
            <button key={w} type="button" aria-pressed={width === w} onClick={() => setWidth(w)}>
              {t.posts.widths[w]}
            </button>
          ))}
        </div>
        <button type="button" className="link" onClick={onClose}>
          {t.posts.close}
        </button>
      </div>
      <div className={`feed-frame ${width}`}>
        <Preview {...props} expanded />
      </div>
    </dialog>
  );
}

function HistoryPanel({
  workspaceId,
  post,
  timeZone,
  canRestore,
  restoreHint,
  onRestored,
  onClose,
}: {
  workspaceId: string;
  post: Post;
  timeZone: string;
  canRestore: boolean;
  restoreHint: string;
  onRestored: (p: Post) => void;
  onClose: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const [versions, setVersions] = useState<PostVersion[]>([]);
  const [picked, setPicked] = useState<PostVersion | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const current = versions.find((v) => v.is_current) ?? versions[0] ?? null;

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const opener = document.activeElement as HTMLElement | null;
    el.showModal();
    document.body.style.overflow = 'hidden';
    listPostVersions(workspaceId, post.id)
      .then((list) => {
        setVersions(list);
        setPicked(list.find((v) => !v.is_current) ?? list[0] ?? null);
      })
      .catch((e) => setError(errorText(e)));
    return () => {
      document.body.style.overflow = '';
      opener?.focus?.();
    };
  }, [workspaceId, post.id]);

  const parts = picked && current ? diffWords(current.body, picked.body) : [];
  const mediaId = picked?.media_ids[0];
  const mediaSrc = mediaId ? `/api/v1/workspaces/${workspaceId}/media/${mediaId}` : null;

  async function restore() {
    if (!picked || !canRestore) return;
    setBusy(true);
    setError('');
    try {
      const result = await restorePostVersion(workspaceId, post.id, picked.id);
      onRestored(result);
      onClose();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <dialog
      ref={ref}
      className="modal history-modal"
      aria-label={t.posts.history}
      onClose={onClose}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="row-between">
        <h2>{t.posts.history}</h2>
        <button type="button" className="link" onClick={onClose}>
          {t.posts.close}
        </button>
      </div>
      <p className="muted small">{t.posts.historyCap}</p>
      <div className="history-layout">
        <ul className="history-list">
          {versions.map((v) => (
            <li key={v.id}>
              <button
                type="button"
                className={picked?.id === v.id ? 'history-item active' : 'history-item'}
                onClick={() => setPicked(v)}
              >
                <span>{formatDateTime(v.created_at, timeZone)}</span>
                <span className="muted small">{v.author_name}</span>
                <span className="post-snippet" dir="auto">{truncateCodePoints(v.body, 80) || '—'}</span>
                <span className="badges">
                  {v.is_current && <span className="badge">{t.posts.currentVersion}</span>}
                  {v.approved && <span className="badge ok-badge">{t.posts.approvedVersion}</span>}
                </span>
              </button>
            </li>
          ))}
        </ul>
        <div className="history-detail">
          {picked ? (
            <>
              <div className="diff-body" dir="auto">
                {parts.map((p, i) =>
                  p.type === 'equal' ? (
                    <span key={i}>{p.text}</span>
                  ) : p.type === 'add' ? (
                    <ins key={i}>{p.text}</ins>
                  ) : (
                    <del key={i}>{p.text}</del>
                  ),
                )}
              </div>
              {mediaSrc && <img className="history-thumb" src={mediaSrc} alt="" />}
              {picked.link && (
                <div className="li-link-card">
                  <div className="li-link-title">{picked.link.title}</div>
                  {picked.link.description && <div className="muted small">{picked.link.description}</div>}
                  <div className="muted small">{picked.link.url}</div>
                </div>
              )}
              <button
                type="button"
                className="primary"
                disabled={busy || !canRestore || picked.is_current}
                title={!canRestore ? restoreHint : picked.is_current ? t.posts.alreadyCurrent : undefined}
                onClick={() => void restore()}
              >
                {t.posts.restoreVersion}
              </button>
            </>
          ) : (
            <p className="muted">{t.posts.historyEmpty}</p>
          )}
        </div>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
    </dialog>
  );
}

function TemplatePicker({
  workspaceId,
  onPick,
  onClose,
}: {
  workspaceId: string;
  onPick: (filled: { body: string; link: LinkCard | null; campaign_id: string | null; leftovers: string[] }) => void;
  onClose: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const [items, setItems] = useState<PostTemplate[]>([]);
  const [search, setSearch] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const opener = document.activeElement as HTMLElement | null;
    el.showModal();
    document.body.style.overflow = 'hidden';
    listTemplates(workspaceId)
      .then(setItems)
      .catch((e) => setError(errorText(e)));
    return () => {
      document.body.style.overflow = '';
      opener?.focus?.();
    };
  }, [workspaceId]);

  const filtered = items.filter((x) => {
    const q = search.trim().toLowerCase();
    if (!q) return true;
    return (
      x.name.toLowerCase().includes(q) ||
      x.tags.some((tag) => tag.toLowerCase().includes(q)) ||
      (x.campaign_name ?? '').toLowerCase().includes(q)
    );
  });

  async function choose(id: string) {
    setBusy(true);
    setError('');
    try {
      const used = await useTemplate(workspaceId, id);
      onPick({
        body: used.body,
        link: used.link,
        campaign_id: used.campaign_id,
        leftovers: used.placeholders_left,
      });
      onClose();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <dialog
      ref={ref}
      className="modal"
      aria-label={t.posts.fromTemplate}
      onClose={onClose}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="row-between">
        <h2>{t.posts.fromTemplate}</h2>
        <button type="button" className="link" onClick={onClose}>
          {t.posts.close}
        </button>
      </div>
      <input
        type="search"
        value={search}
        onChange={(e) => setSearch(e.target.value)}
        placeholder={t.templates.search}
        aria-label={t.templates.search}
      />
      <ul className="post-items">
        {filtered.map((item) => (
          <li key={item.id}>
            <button type="button" className="post-item" disabled={busy} onClick={() => void choose(item.id)}>
              <span className="post-snippet">{item.name}</span>
              <span className="muted small">
                {item.campaign_name ? `${item.campaign_name} · ` : ''}
                {t.templates.used(item.use_count)}
              </span>
            </button>
          </li>
        ))}
      </ul>
      {filtered.length === 0 && <p className="muted">{t.templates.none}</p>}
      {error && <p className="error" role="alert">{error}</p>}
    </dialog>
  );
}

export default function Posts({
  me,
  focusPostId,
  onOpenAudiences,
}: {
  me: Me;
  focusPostId?: string | null;
  onOpenAudiences?: () => void;
}) {
  const membership = currentMembership(me);
  const role = membership?.role;
  const canWrite = role === 'owner' || role === 'editor' || role === 'approver';
  const canApprove = role === 'owner' || role === 'approver';

  const [counts, setCounts] = useState<StatusCounts | null>(null);
  const [matchCounts, setMatchCounts] = useState<StatusCounts | null>(null);
  const [accounts, setAccounts] = useState<LinkedInAccount[]>([]);
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [newCampaignId, setNewCampaignId] = useState('');
  const [audiences, setAudiences] = useState<Audience[]>([]);
  const [newAudienceId, setNewAudienceId] = useState('');
  const [requireApproval, setRequireApproval] = useState(true);
  const [timeZone, setTimeZone] = useState('UTC');
  const [selected, setSelected] = useState<Post | null>(null);
  const [draft, setDraft] = useState<Draft>(() => emptyDraft());
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const editorHeadingRef = useRef<HTMLHeadingElement>(null);
  const [uploadPct, setUploadPct] = useState<number | null>(null);
  const [fullPreview, setFullPreview] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [showTemplates, setShowTemplates] = useState(false);
  const [showLinkImport, setShowLinkImport] = useState(false);
  const [placeholdersLeft, setPlaceholdersLeft] = useState<string[]>([]);
  const [when, setWhen] = useState(() => defaultScheduleValue('UTC'));
  const [scheduleQuickPicks, setScheduleQuickPicks] = useState<string[]>([...COMMON_TIMES]);
  const [msg, setMsg] = useState<{ ok?: string; error?: string }>({});
  const [busy, setBusy] = useState(false);
  const [search, setSearch] = useState('');
  const [query, setQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<PostStatus | ''>('');
  // Editor / posts list / ideas. All stay mounted so a draft survives switching tabs.
  // Address: ?post=<id>, ?tab=new, ?tab=ideas, else the posts list.
  const [view, setView] = useState<PostsView>(() => {
    const q = new URLSearchParams(window.location.search);
    if (focusPostId || q.get('post') || q.get('tab') === 'new') return 'editor';
    if (q.get('tab') === 'ideas') return 'ideas';
    return 'list';
  });
  const [focusIdeaCapture, setFocusIdeaCapture] = useState(false);
  const [allPublished, setAllPublished] = useState(false);
  const [neverSay, setNeverSay] = useState<string[]>([]);
  const [storyBankNumbers, setStoryBankNumbers] = useState<string[]>([]);
  const wsId = membership?.workspace_id ?? '';
  const active = useMemo(() => accounts.filter((a) => a.status === 'active'), [accounts]);
  const showListError = (e: unknown) => setMsg({ error: errorText(e) });

  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(searchTerm(search)), 300);
    return () => window.clearTimeout(timer);
  }, [search]);

  const postPages = usePostPages(
    wsId,
    { exclude_ideas: true, status: statusFilter || undefined, q: query || undefined },
    showListError,
  );
  const ideaPages = usePostPages(wsId, { status: 'idea' }, showListError);
  const items = postPages.items;
  // "No posts yet" only after the server answered; before that the list is unknown, not empty.
  const listState = postPages.state;
  const tabCounts = tabCountsOf(counts ?? {});
  const filtering = !!query || !!statusFilter;
  const totals = groupTotals((query ? matchCounts : counts) ?? {}, statusFilter);
  // Posts still being worked on are all shown; published ones are history: the newest few, the rest on request.
  const workingItems = items.filter((p) => p.status !== 'published');
  const publishedItems = items.filter((p) => p.status === 'published');

  const countsRun = useRef(0);
  const latestQuery = useRef(query);
  latestQuery.current = query;
  const loadCounts = useCallback(() => {
    if (!wsId) return;
    const query = latestQuery.current;
    const run = ++countsRun.current;
    Promise.all([countPosts(wsId), query ? countPosts(wsId, { q: query, exclude_ideas: true }) : null])
      .then(([all, matching]) => {
        if (run !== countsRun.current) return;
        setCounts(all.counts);
        setMatchCounts(matching ? matching.counts : null);
      })
      .catch((e) => setMsg({ error: errorText(e) }));
  }, [wsId]);

  useEffect(loadCounts, [loadCounts, query]);

  const selectedId = useRef<string | null>(null);
  selectedId.current = selected?.id ?? null;
  const reloadPosts = postPages.reload;
  const reloadIdeas = ideaPages.reload;
  const load = useCallback(() => {
    if (!wsId) return;
    loadCounts();
    void Promise.all([reloadPosts(), reloadIdeas()]).then(async ([list, ideas]) => {
      const id = selectedId.current;
      if (!id || !list || !ideas) return;
      // The open post may be filtered out or on a later page: ask for it on its own then.
      let fresh: Post | null = list.find((p) => p.id === id) ?? ideas.find((p) => p.id === id) ?? null;
      if (!fresh) {
        try {
          fresh = await getPost(wsId, id);
        } catch (e) {
          if (!(e instanceof ApiError && e.status === 404)) return;
        }
      }
      setSelected((cur) => (cur && cur.id === id ? fresh : cur));
    });
  }, [wsId, loadCounts, reloadPosts, reloadIdeas]);

  useEffect(() => {
    if (!wsId) return;
    listAccounts(wsId).then(setAccounts).catch(() => setAccounts([]));
    listCampaigns(wsId).then(setCampaigns).catch(() => setCampaigns([]));
    listAudiences(wsId)
      .then((list) => {
        setAudiences(list);
        setNewAudienceId((cur) => cur || (list.find((a) => a.is_default)?.id ?? ''));
      })
      .catch(() => setAudiences([]));
    getSettings(wsId)
      .then((s) => {
        setRequireApproval(s.require_approval);
        setTimeZone(s.time_zone);
        setWhen(defaultScheduleValue(s.time_zone));
      })
      .catch(() => setRequireApproval(true));
    getVoiceProfile(wsId)
      .then((p) => {
        setNeverSay(p.never_say);
        const nums: string[] = [];
        const seen = new Set<string>();
        for (const item of p.story_bank) {
          for (const m of item.matchAll(/(?<![\p{L}\p{N}_])(\d+(?:[.,]\d+)?)(?![\p{L}\p{N}_])/gu)) {
            const key = m[1].replace(',', '.');
            if (seen.has(key)) continue;
            seen.add(key);
            nums.push(m[1]);
          }
        }
        setStoryBankNumbers(nums);
      })
      .catch(() => {
        setNeverSay([]);
        setStoryBankNumbers([]);
      });
  }, [wsId]);

  // Refresh while something is on its way to LinkedIn.
  const inFlight = !!(counts?.scheduled || counts?.publishing);
  useEffect(() => {
    if (!inFlight) return;
    const timer = window.setInterval(load, 10_000);
    return () => window.clearInterval(timer);
  }, [inFlight, load]);

  useEffect(() => {
    if (!selected && !draft.account_id && active[0]) setDraft((d) => ({ ...d, account_id: active[0].id }));
  }, [active]); // eslint-disable-line react-hooks/exhaustive-deps

  // Opened from the calendar, a campaign or the approval queue.
  useEffect(() => {
    if (!wsId || !focusPostId) return;
    getPost(wsId, focusPostId)
      .then((p) => {
        setSelected(p);
        setMsg({});
      })
      .catch((e) => setMsg({ error: errorText(e) }));
  }, [wsId, focusPostId]);

  useEffect(() => {
    if (selected?.status === 'scheduled' && selected.scheduled_at) setWhen(toLocalInput(selected.scheduled_at, timeZone));
  }, [selected?.id, selected?.scheduled_at, timeZone]); // eslint-disable-line react-hooks/exhaustive-deps

  // Clock popover quick picks: workspace common times plus best-time hours when metrics exist.
  const scheduleAudienceId = selected?.effective_audience_id ?? (newAudienceId || null);
  useEffect(() => {
    if (!wsId) return;
    let cancelled = false;
    getBestTimes(wsId, scheduleAudienceId)
      .then((data) => {
        if (cancelled) return;
        const fromBest = data.slots.map((s) => `${String(s.hour).padStart(2, '0')}:00`);
        setScheduleQuickPicks([...new Set([...COMMON_TIMES, ...fromBest])].slice(0, 12));
      })
      .catch(() => {
        if (!cancelled) setScheduleQuickPicks([...COMMON_TIMES]);
      });
    return () => {
      cancelled = true;
    };
  }, [wsId, scheduleAudienceId]);

  useEffect(() => {
    if (selected) {
      setDraft(draftFromPost(selected));
      setPlaceholdersLeft([]);
    }
  }, [selected?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  // Unsaved edits: the menu, Back, sign-out and closing the tab ask before dropping them (nav.ts / App.tsx).
  const dirty = isDraftDirty(selected, draft);
  useEffect(() => {
    setUnsaved(dirty);
  }, [dirty]);
  useEffect(() => () => setUnsaved(false), []);

  // The open post / tab is part of the address, so a reload or a copied link opens it again.
  useEffect(() => {
    if (view === 'list') replaceUrl(sectionUrl('posts'));
    else if (view === 'ideas') replaceUrl(sectionUrl('posts', { tab: 'ideas' }));
    else replaceUrl(sectionUrl('posts', selected ? { post: selected.id } : { tab: 'new' }));
  }, [selected?.id, view]); // eslint-disable-line react-hooks/exhaustive-deps

  // Opened from elsewhere (calendar, campaign, approvals, notifications): show it in the editor tab.
  useEffect(() => {
    if (focusPostId) setView('editor');
  }, [focusPostId]);

  if (!membership) return <p className="muted">{t.settings.noWorkspace}</p>;

  /** Switch the editor to another post (or a new one) - asks first when there are unsaved edits. */
  async function openInEditor(p: Post) {
    if (p.id !== selected?.id && !(await confirmDiscard())) return;
    setSelected(p);
    setMsg({});
    revealEditor();
  }

  /** Switch to the editor tab and move focus to its heading (keyboard and screen-reader users land there). */
  function revealEditor() {
    setView('editor');
    requestAnimationFrame(() => {
      const el = editorHeadingRef.current;
      if (!el) return;
      el.scrollIntoView({ block: 'start' });
      el.focus({ preventScroll: true });
    });
  }

  const TAB_ORDER: PostsView[] = ['editor', 'list', 'ideas'];

  /** Tabs: arrow keys move between them (either arrow, so it works the same in right-to-left), Home/End jump. */
  function onTabKey(e: KeyboardEvent<HTMLButtonElement>) {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(e.key)) return;
    e.preventDefault();
    const i = TAB_ORDER.indexOf(view);
    const next =
      e.key === 'Home'
        ? TAB_ORDER[0]
        : e.key === 'End'
          ? TAB_ORDER[TAB_ORDER.length - 1]
          : TAB_ORDER[(i + 1) % TAB_ORDER.length];
    setView(next);
    document.getElementById(`posts-tab-${next}`)?.focus();
  }

  async function startNew() {
    if (!(await confirmDiscard())) return;
    replaceUrl(sectionUrl('posts'));
    setSelected(null);
    setNewCampaignId('');
    setNewAudienceId(audiences.find((a) => a.is_default)?.id ?? '');
    setDraft(emptyDraft(active[0]?.id ?? ''));
    setPlaceholdersLeft([]);
    setMsg({});
    revealEditor();
  }

  /** Ideas live on their own tab with quick capture — not the full post editor (prompt 56). */
  async function openIdeasTab(focusCapture = false) {
    if (!(await confirmDiscard())) return;
    setSelected(null);
    setDraft(emptyDraft(active[0]?.id ?? ''));
    setPlaceholdersLeft([]);
    setMsg({});
    setView('ideas');
    setFocusIdeaCapture(focusCapture);
  }

  async function pickMedia(file: File | undefined) {
    if (!file) return;
    const isVideo = file.type === 'video/mp4' || /\.mp4$/i.test(file.name);
    if (isVideo) {
      if (file.size > MAX_VIDEO_BYTES) return setMsg({ error: t.posts.videoTooLarge });
      if (file.size < MIN_VIDEO_BYTES) return setMsg({ error: t.posts.videoTooSmall });
      if (draft.link) return setMsg({ error: t.errors.video_with_link });
    } else {
      if (file.size > MAX_IMAGE_BYTES) return setMsg({ error: t.posts.imageTooLarge });
      if (!['image/png', 'image/jpeg', 'image/gif'].includes(file.type)) return setMsg({ error: t.posts.imageType });
    }
    setBusy(true);
    setMsg({});
    setUploadPct(0);
    try {
      const uploaded = await uploadMedia(wsId, file, setUploadPct);
      setDraft((d) => ({ ...d, media: [{ id: uploaded.id, url: uploaded.url, mime_type: uploaded.mime_type }] }));
    } catch (err) {
      setMsg({ error: errorText(err) });
    } finally {
      setBusy(false);
      setUploadPct(null);
    }
  }

  async function run(action: () => Promise<Post | void>, ok: string) {
    setBusy(true);
    setMsg({});
    try {
      const result = await action();
      if (result) setSelected(result);
      setMsg({ ok });
      load();
    } catch (err) {
      setMsg({ error: errorText(err) });
    } finally {
      setBusy(false);
    }
  }

  const status = selected?.status;
  const slimIdea = status === 'idea';
  const editable =
    !status || ['idea', 'draft', 'pending_approval', 'approved', 'scheduled', 'failed'].includes(status);
  const showIdeaFields = slimIdea;
  const imported = !!selected && isImported(selected);
  // An imported post is already live; only its text (and campaign) can still be filled in.
  const importedLive = imported && status === 'published';
  const textEditable = editable || importedLive;
  const accountName = accounts.find((a) => a.id === draft.account_id)?.display_name ?? '';
  const count = countCharacters(draft.body);
  const units = utf16Length(draft.body);
  const styled = styledRatio(draft.body);
  const linkIncomplete = !!draft.link && !draft.link.title.trim();

  async function save() {
    const left = leftoverPlaceholders(draft.body);
    if (left.length) {
      setPlaceholdersLeft(left);
      return setMsg({ error: t.posts.placeholdersRemain(left) });
    }
    setPlaceholdersLeft([]);
    if (selected && importedLive) {
      await run(() => updatePost(wsId, selected.id, { body: draft.body }), t.posts.saved);
      return;
    }
    const savingIdea = status === 'idea' || (!selected && draft.as_idea);
    if (!savingIdea && !draft.account_id) return setMsg({ error: t.posts.chooseAccount });
    if (!savingIdea && linkIncomplete) return setMsg({ error: t.linkCard.titleRequired });
    if (
      selected &&
      status !== 'draft' &&
      status !== 'idea' &&
      !(await askConfirm(t.posts.confirmEditResets))
    ) {
      return;
    }
    await run(
      () =>
        selected
          ? updatePost(wsId, selected.id, {
              body: draft.body,
              ...(status === 'idea'
                ? {
                    idea_topic: draft.idea_topic.trim() || null,
                    idea_format: draft.idea_format.trim() || null,
                  }
                : {
                    account_id: draft.account_id,
                    media_ids: draft.media.map((m) => m.id),
                    link: draft.link,
                  }),
            })
          : draft.as_idea
            ? createPost(wsId, {
                body: draft.body,
                as_idea: true,
                media_ids: [],
                idea_topic: draft.idea_topic.trim() || null,
                idea_format: draft.idea_format.trim() || null,
              })
            : createPost(wsId, {
                account_id: draft.account_id,
                body: draft.body,
                media_ids: draft.media.map((m) => m.id),
                campaign_id: newCampaignId || null,
                audience_id: newAudienceId || null,
                link: draft.link,
              }),
      t.posts.saved,
    );
  }

  const canRestoreVersion =
    !!selected &&
    (['idea', 'draft', 'pending_approval', 'approved', 'failed'].includes(selected.status) ||
      (isImported(selected) && selected.status === 'published'));
  const restoreHint = selected?.status === 'scheduled' ? t.posts.restoreScheduledHint : t.posts.restoreNotEditable;

  const fmt = { format: (d: Date) => formatDateTime(d, timeZone) };
  const canSchedule = status === 'approved' || status === 'failed' || (status === 'draft' && !requireApproval);
  // The audience the post is reported under: its own, else its campaign's (for a new post: the pick, else the
  // chosen campaign's). Used for the best-time suggestions and the "for the audience that is …" note.
  const inheritedAudience = selected
    ? selected.audience_id
      ? null
      : (audiences.find((a) => a.id === selected.effective_audience_id) ?? null)
    : (audiences.find((a) => a.id === campaigns.find((c) => c.id === newCampaignId)?.audience_id) ?? null);
  const effectiveAudience = selected
    ? (audiences.find((a) => a.id === selected.effective_audience_id) ?? null)
    : (audiences.find((a) => a.id === newAudienceId) ?? inheritedAudience);
  const audienceCodeOf = (p: Post) => audiences.find((a) => a.id === p.effective_audience_id)?.code ?? null;
  const audienceWhen = effectiveAudience && effectiveAudience.time_zone !== timeZone ? shiftZone(when, timeZone, effectiveAudience.time_zone) : null;
  const audienceTimeNote = audienceWhen ? (
    <span className="audience-time">{t.posts.audienceTime(audienceWhen.replace('T', ' '), effectiveAudience?.time_zone ?? '')}</span>
  ) : null;
  const unknownOutcome = !!selected?.last_error && /unknown_outcome|timeout/.test(selected.last_error);

  /** One post in the list tab (the same card in both groups). */
  const postItem = (p: Post) => {
    const shown = displaySnippet(p.body, isImported(p));
    return (
      <li key={p.id}>
        <button
          type="button"
          className={selected?.id === p.id ? 'post-item active' : 'post-item'}
          aria-current={selected?.id === p.id ? 'true' : undefined}
          onClick={() => openInEditor(p)}
        >
          <span className="post-tags">
          <span
            className={`status status-${p.status}`}
            title={
              p.status === 'failed' && p.last_error
                ? publishErrorText(p.last_error).message
                : undefined
            }
          >
            {t.posts.statuses[p.status]}
          </span>
          {p.status === 'idea' && (p.idea_topic || p.idea_format) && (
            <span className="badge" title={[p.idea_topic, p.idea_format].filter(Boolean).join(' · ')}>
              {[p.idea_topic, p.idea_format].filter(Boolean).join(' · ')}
            </span>
          )}
          {audienceCodeOf(p) && (
            <span className="badge audience" title={t.posts.audience}>
              <span className="visually-hidden">{t.posts.audience}: </span>
              {audienceCodeOf(p)}
            </span>
          )}
          {p.external_source === 'linkedin_export' && (
            <span className="badge imported" title={t.posts.importedTitle}>
              {t.posts.imported}
            </span>
          )}
          {(p.status === 'scheduled' || p.status === 'failed') && p.account_needs_reconnect_reason && (
            <span
              className="badge warn"
              title={t.posts.accountNeedsReconnect(
                publishErrorReasonLabel(p.account_needs_reconnect_reason),
              )}
            >
              {t.posts.needsReconnectShort}
            </span>
          )}
          </span>
          {/* The failure reason as text, not only as a hover tooltip (touch and keyboard users). */}
          {p.status === 'failed' && p.last_error && (
            <span className="small fail-reason">{publishErrorText(p.last_error).message}</span>
          )}
          <span className={shown.placeholder ? 'post-snippet muted' : 'post-snippet'} dir="auto">
            {truncateCodePoints(shown.text, 90)}
          </span>
          <span className="muted small post-when">
            {p.published_at
              ? fmt.format(new Date(p.published_at))
              : p.scheduled_at
                ? fmt.format(new Date(p.scheduled_at))
                : fmt.format(new Date(p.updated_at))}
          </span>
        </button>
      </li>
    );
  };

  return (
    <div className="posts-tabs">
      <div className="tabs-bar">
        <div className="tabs" role="tablist" aria-label={t.posts.list}>
          <button
            type="button"
            role="tab"
            id="posts-tab-editor"
            aria-selected={view === 'editor'}
            aria-controls="posts-panel-editor"
            tabIndex={view === 'editor' ? 0 : -1}
            onClick={() => setView('editor')}
            onKeyDown={onTabKey}
          >
            {selected ? t.posts.edit : t.posts.compose}
            {dirty && (
              <span className="tab-dot" aria-hidden="true">
                {' '}•
              </span>
            )}
            {dirty && <span className="visually-hidden"> ({t.posts.unsavedTab})</span>}
          </button>
          <button
            type="button"
            role="tab"
            id="posts-tab-list"
            aria-selected={view === 'list'}
            aria-controls="posts-panel-list"
            tabIndex={view === 'list' ? 0 : -1}
            onClick={() => setView('list')}
            onKeyDown={onTabKey}
          >
            {t.posts.list}
            {counts && <span className="tab-count"> ({tabCounts.posts})</span>}
          </button>
          <button
            type="button"
            role="tab"
            id="posts-tab-ideas"
            aria-selected={view === 'ideas'}
            aria-controls="posts-panel-ideas"
            tabIndex={view === 'ideas' ? 0 : -1}
            onClick={() => {
              void openIdeasTab(false);
            }}
            onKeyDown={onTabKey}
          >
            {t.posts.ideasTab}
            {counts && <span className="tab-count"> ({tabCounts.ideas})</span>}
          </button>
        </div>
        {canWrite && (
          <div className="tabs-actions">
            <button type="button" className="primary" onClick={() => void startNew()}>
              <Icon name="plus" size={16} />
              {t.posts.new}
            </button>
            {view !== 'ideas' && (
              <button type="button" onClick={() => void openIdeasTab(true)}>
                {t.posts.newIdea}
              </button>
            )}
            <button
              type="button"
              onClick={() => {
                // A successful import opens the imported post in the editor, replacing the current draft.
                void confirmDiscard().then((ok) => ok && setShowLinkImport(true));
              }}
              title={t.linkImport.buttonHint}
            >
              {t.linkImport.button}
            </button>
          </div>
        )}
      </div>

      {view === 'ideas' && (
        <IdeasTab
          workspaceId={wsId}
          items={ideaPages.items}
          paging={ideaPages}
          total={tabCounts.ideas}
          accounts={accounts}
          timeZone={timeZone}
          canWrite={canWrite}
          aiOn={!!me.ai_assist}
          isOwner={role === 'owner'}
          focusCapture={focusIdeaCapture}
          onChanged={() => {
            setFocusIdeaCapture(false);
            load();
          }}
          onPromoted={(draftPost) => {
            setFocusIdeaCapture(false);
            setSelected(draftPost);
            setDraft(draftFromPost(draftPost));
            setMsg({ ok: t.posts.ideaPromoted });
            revealEditor();
            load();
          }}
        />
      )}

      <section
        className="card posts-list-tab"
        role="tabpanel"
        id="posts-panel-list"
        aria-labelledby="posts-tab-list"
        hidden={view !== 'list'}
      >
        <div className="list-head">
          <h2 className="visually-hidden">{t.posts.list}</h2>
        </div>
        {listState === 'loading' && (
          <p className="muted" role="status">
            {t.loading}
          </p>
        )}
        {(tabCounts.posts + tabCounts.ideas > 0 || items.length > 0 || filtering || search !== '') && (
          <div className="list-filters">
            <input
              className="templates-search"
              type="search"
              value={search}
              maxLength={POST_SEARCH_MAX}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={t.posts.search}
              aria-label={t.posts.search}
            />
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value as PostStatus | '')}
              aria-label={t.posts.statusFilter}
            >
              <option value="">{t.posts.allStatuses}</option>
              {(Object.keys(t.posts.statuses) as PostStatus[])
                .filter((st) => st !== 'idea')
                .map((st) => (
                  <option key={st} value={st}>
                    {t.posts.statuses[st]}
                  </option>
                ))}
            </select>
          </div>
        )}
        {listState === 'ready' && items.length === 0 && !filtering && <p className="muted">{t.posts.none}</p>}
        {listState === 'ready' && items.length === 0 && filtering && (
          <p className="muted" role="status">
            {t.posts.noMatch}
          </p>
        )}
        {workingItems.length > 0 && (
          <>
            <h3 className="list-group-title">
              {t.posts.inProgress} <span className="muted">({Math.max(totals.working, workingItems.length)})</span>
            </h3>
            <ul className="post-items">{workingItems.map(postItem)}</ul>
          </>
        )}
        {publishedItems.length > 0 && (
          <>
            <h3 className="list-group-title">
              {t.posts.publishedGroup} <span className="muted">({Math.max(totals.published, publishedItems.length)})</span>
            </h3>
            <ul className="post-items" id="published-posts">
              {(allPublished ? publishedItems : publishedItems.slice(0, SHOW_FIRST)).map(postItem)}
            </ul>
            <ShowMore
              total={publishedItems.length}
              expanded={allPublished}
              onToggle={() => setAllPublished((v) => !v)}
              controls="published-posts"
            />
          </>
        )}
        <LoadMore
          hasMore={postPages.hasMore}
          busy={postPages.loadingMore}
          onClick={() => {
            setAllPublished(true);
            void postPages.loadMore();
          }}
          loaded={items.length}
          total={totals.working + totals.published}
        />
      </section>

      <section
        className="card posts-editor"
        role="tabpanel"
        id="posts-panel-editor"
        aria-labelledby="posts-tab-editor"
        hidden={view !== 'editor'}
      >
        <h2 ref={editorHeadingRef} tabIndex={-1} className="editor-title">
          {slimIdea ? t.posts.statuses.idea : selected ? t.posts.edit : t.posts.new}
        </h2>
        {showIdeaFields && canWrite && (
          <p className="muted small" role="status">
            {t.posts.ideaHint}
          </p>
        )}
        {dirty && canWrite && textEditable && (
          <p className="muted small unsaved-note" role="status">
            {t.ux.unsavedNote}
          </p>
        )}
        {!slimIdea && active.length === 0 && <p className="error">{t.posts.noActiveAccount}</p>}
        {selected?.last_review_comment && (
          <p className="banner">
            {t.posts.reviewComment} <span dir="auto">{selected.last_review_comment}</span>
          </p>
        )}
        {selected?.status === 'failed' && selected.last_error && (() => {
          const pe = publishErrorText(selected.last_error);
          return (
            <p className="error">
              {t.posts.failedWith} {pe.message}
              {pe.whatToDo && <><br />{pe.whatToDo}</>}
              {unknownOutcome && !pe.whatToDo && <><br />{t.posts.checkLinkedInFirst}</>}
            </p>
          );
        })()}
        {selected &&
          (selected.status === 'scheduled' || selected.status === 'failed') &&
          selected.account_needs_reconnect_reason && (
            <p className="banner" role="status">
              {t.posts.accountNeedsReconnect(publishErrorReasonLabel(selected.account_needs_reconnect_reason))}{' '}
              <a href="/?section=accounts">{t.posts.goToAccounts}</a>
            </p>
          )}
        {selected?.status === 'published' && selected.linkedin_url && (
          <p className="ok">
            {t.posts.publishedAt} {selected.published_at && fmt.format(new Date(selected.published_at))} ·{' '}
            <a href={selected.linkedin_url} target="_blank" rel="noopener noreferrer">
              {t.posts.viewOnLinkedIn}
            </a>
          </p>
        )}
        {selected?.status === 'published' && canWrite && (
          <details className="repurpose">
            <summary>{t.posts.repurpose}</summary>
            <p className="muted small">{t.posts.repurposeHint}</p>
            <div className="actions">
              {(
                [
                  { mode: 'copy' as RepurposeMode, label: t.posts.repurposeCopy },
                  ...(me.ai_assist
                    ? [
                        { mode: 'shorten' as RepurposeMode, label: t.posts.repurposeShorten },
                        { mode: 'translate_en' as RepurposeMode, label: t.posts.repurposeTranslateEn },
                        { mode: 'translate_he' as RepurposeMode, label: t.posts.repurposeTranslateHe },
                        { mode: 'reformat' as RepurposeMode, label: t.posts.repurposeReformat },
                      ]
                    : []),
                ]
              ).map(({ mode, label }) => (
                <button
                  key={mode}
                  type="button"
                  disabled={busy || !selected.body.trim()}
                  onClick={() => {
                    void (async () => {
                      setBusy(true);
                      setMsg({});
                      try {
                        const out = await repurposePost(wsId, selected.id, mode);
                        const created = out.post;
                        setSelected(created);
                        setDraft(draftFromPost(created));
                        revealEditor();
                        const foreign =
                          out.warnings.includes('foreign_script') && out.foreign_words.length
                            ? ` ${t.ai.foreignScript(out.foreign_words.join(', '))}`
                            : '';
                        setMsg({ ok: `${t.posts.repurposed}${foreign}` });
                        load();
                      } catch (err) {
                        setMsg({ error: errorText(err) });
                      } finally {
                        setBusy(false);
                      }
                    })();
                  }}
                >
                  {label}
                </button>
              ))}
            </div>
          </details>
        )}
        {selected?.status === 'scheduled' && selected.scheduled_at && (
          <p className="ok">
            {t.posts.scheduledFor} {fmt.format(new Date(selected.scheduled_at))}
          </p>
        )}
        {selected?.status === 'publishing' && <p className="muted">{t.posts.publishing}</p>}

        {canWrite && !selected && !slimIdea && (
          <div className="actions" style={{ marginBottom: 8 }}>
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                // Picking a template replaces the text typed so far.
                void confirmDiscard().then((ok) => ok && setShowTemplates(true));
              }}
            >
              {t.posts.fromTemplate}
            </button>
          </div>
        )}
        <div className="form wide">
          {showIdeaFields && (
            <>
              <label>
                {t.posts.ideaTopic}
                <input
                  type="text"
                  value={draft.idea_topic}
                  maxLength={80}
                  disabled={!canWrite || !editable}
                  placeholder={t.posts.ideaTopicPlaceholder}
                  onChange={(e) => setDraft({ ...draft, idea_topic: e.target.value })}
                />
              </label>
              <label>
                {t.posts.ideaFormat}
                <input
                  type="text"
                  value={draft.idea_format}
                  maxLength={64}
                  disabled={!canWrite || !editable}
                  placeholder={t.posts.ideaFormatPlaceholder}
                  onChange={(e) => setDraft({ ...draft, idea_format: e.target.value })}
                />
              </label>
            </>
          )}
          {!slimIdea && (
          <label>
            {t.posts.account}
            <select
              value={draft.account_id}
              disabled={!canWrite || !editable}
              onChange={(e) => setDraft({ ...draft, account_id: e.target.value })}
            >
              <option value="">{t.posts.chooseAccount}</option>
              {accounts.map((a) => (
                <option key={a.id} value={a.id} disabled={a.status !== 'active'}>
                  {a.display_name}
                  {a.status !== 'active' ? ` (${t.accounts.statuses[a.status]})` : ''}
                </option>
              ))}
            </select>
          </label>
          )}
          {!slimIdea && (
            <>
              <label>
                {t.posts.campaign}
                <select
                  value={selected ? (selected.campaign_id ?? '') : newCampaignId}
                  disabled={!canWrite || busy || status === 'publishing'}
                  onChange={(e) => {
                    const value = e.target.value;
                    if (!selected) return setNewCampaignId(value);
                    void run(() => updatePost(wsId, selected.id, { campaign_id: value || null }), t.posts.campaignSaved);
                  }}
                >
                  <option value="">{t.posts.noCampaign}</option>
                  {campaigns
                    .filter((c) => c.status !== 'archived' || c.id === selected?.campaign_id)
                    .map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name}
                      </option>
                    ))}
                </select>
              </label>
              <label>
                {t.posts.audience}
                <select
                  value={selected ? (selected.audience_id ?? '') : newAudienceId}
                  disabled={!canWrite || busy || status === 'publishing' || audiences.length === 0}
                  onChange={(e) => {
                    const value = e.target.value;
                    if (!selected) return setNewAudienceId(value);
                    void run(() => updatePost(wsId, selected.id, { audience_id: value || null }), t.posts.audienceSaved);
                  }}
                >
                  <option value="">
                    {audiences.length === 0
                      ? t.posts.noAudiencesOption
                      : inheritedAudience
                        ? t.posts.inheritedAudience(`${inheritedAudience.code} · ${inheritedAudience.name}`)
                        : t.posts.noAudience}
                  </option>
                  {audiences.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.code} · {a.name} ({a.time_zone})
                    </option>
                  ))}
                </select>
                {audiences.length === 0 && canWrite && (
                  <span className="muted small">
                    {t.posts.noAudiencesYet}{' '}
                    {onOpenAudiences && (
                      <button type="button" className="link" onClick={onOpenAudiences}>
                        {t.posts.setUpAudiences}
                      </button>
                    )}
                  </span>
                )}
              </label>
            </>
          )}
          {importedLive && canWrite && <p className="muted small">{t.posts.importedHint}</p>}
          {/* Not a wrapping <label>: it would label the first toolbar button instead of the text area. */}
          <div className="field">
            <label htmlFor="post-body">{slimIdea ? t.posts.ideaCaptureLabel : t.posts.text}</label>
            {canWrite && textEditable && !slimIdea && (
              <EditorToolbar
                textareaRef={textareaRef}
                value={draft.body}
                onChange={(body) => setDraft({ ...draft, body })}
                disabled={busy}
              />
            )}
            <textarea
              id="post-body"
              ref={textareaRef}
              dir="auto"
              rows={slimIdea ? 6 : 10}
              value={draft.body}
              disabled={!canWrite || !textEditable}
              placeholder={imported ? t.posts.importedPlaceholder : undefined}
              className={placeholdersLeft.length ? 'has-placeholders' : undefined}
              onChange={(e) => {
                const body = e.target.value;
                setDraft({ ...draft, body });
                setPlaceholdersLeft(leftoverPlaceholders(body));
              }}
            />
          </div>
          <div className="counter-row">
            <span
              className={count > MAX_CHARS ? 'counter over' : count > MAX_CHARS - 200 ? 'counter warn' : 'counter'}
              dir="ltr"
              title={units !== count ? t.editor.unitsHint(units) : undefined}
            >
              {count} / {MAX_CHARS}
              {units !== count && <span className="muted"> ({units})</span>}
            </span>
            {!slimIdea && styled > 0.2 && <span className="muted small warn-text">{t.editor.accessibilityWarning}</span>}
          </div>
          {!slimIdea && placeholdersLeft.length > 0 && (
            <p className="muted small warn-text" role="status">
              {t.posts.placeholdersRemain(placeholdersLeft)}
            </p>
          )}
          {canWrite && textEditable && !slimIdea && (
            <HashtagPicker workspaceId={wsId} body={draft.body} onChange={(body) => setDraft({ ...draft, body })} disabled={busy} />
          )}
          {canWrite && textEditable && !slimIdea && me.ai_assist && (
            <AiAssistant
              workspaceId={wsId}
              destination={me.ai_host ?? null}
              textareaRef={textareaRef}
              value={draft.body}
              onChange={(body) => {
                setDraft({ ...draft, body });
                setPlaceholdersLeft(leftoverPlaceholders(body));
              }}
              disabled={busy}
            />
          )}
          {canWrite && textEditable && !slimIdea && (
            <DraftFromIdea
              workspaceId={wsId}
              idea={draft.body}
              aiOn={!!me.ai_assist}
              isOwner={role === 'owner'}
              disabled={busy}
              useLabel={t.draftIdea.replacePost}
              onUse={(d) => {
                setDraft({ ...draft, body: d.text });
                setPlaceholdersLeft(leftoverPlaceholders(d.text));
              }}
            />
          )}
          {textEditable && !slimIdea && (
            <HookIdeas
              key={wsId}
              workspaceId={wsId}
              body={draft.body}
              aiOn={!!me.ai_assist}
              canWrite={canWrite}
              disabled={busy}
              onChange={(body) => {
                setDraft({ ...draft, body });
                setPlaceholdersLeft(leftoverPlaceholders(body));
              }}
            />
          )}
          {!slimIdea && canWrite && editable && (
            <div className="image-row">
              {draft.media.length === 0 ? (
                <label className="file-btn">
                  {t.posts.addMedia}
                  <input
                    type="file"
                    accept="image/png,image/jpeg,image/gif,video/mp4"
                    disabled={busy}
                    onChange={(e) => {
                      void pickMedia(e.target.files?.[0]);
                      e.target.value = '';
                    }}
                  />
                </label>
              ) : (
                <button type="button" className="link danger" onClick={() => setDraft({ ...draft, media: [] })}>
                  {draft.media[0]?.mime_type?.startsWith('video/') ? t.posts.removeVideo : t.posts.removeImage}
                </button>
              )}
              {uploadPct !== null ? (
                <progress className="upload" value={uploadPct} max={1} aria-label={t.posts.uploading} />
              ) : (
                <span className="muted small">{t.posts.mediaHint}</span>
              )}
            </div>
          )}
          {!slimIdea &&
            (draft.media[0]?.mime_type?.startsWith('video/') ? (
              <p className="muted small">{t.linkCard.notWithVideo}</p>
            ) : (canWrite && editable) || draft.link ? (
              <LinkCardEditor
                key={selected?.id ?? 'new'}
                workspaceId={wsId}
                value={draft.link}
                onChange={(link) => setDraft({ ...draft, link })}
                disabled={!canWrite || !editable || busy}
                hasImage={draft.media.length > 0}
              />
            ) : null)}
        </div>

        {!slimIdea && (
          <>
            <div className="preview-head">
              <span className="muted small">{t.posts.preview}</span>
              <button type="button" className="link" onClick={() => setFullPreview(true)}>
                {t.posts.fullPreview}
              </button>
            </div>
            <Preview name={accountName} body={draft.body} media={draft.media[0]} link={draft.link} imported={imported} />
            {textEditable && (
              <PrePublishChecklist
                body={draft.body}
                options={{ neverSay, storyBankNumbers }}
              />
            )}
            {fullPreview && (
              <FullPreview
                name={accountName}
                body={draft.body}
                media={draft.media[0]}
                link={draft.link}
                imported={imported}
                onClose={() => setFullPreview(false)}
              />
            )}
          </>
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
        {canWrite && (
          <div className="actions editor-actions">
            {textEditable && (
              <button
                type="button"
                className="primary"
                disabled={
                  busy ||
                  !dirty ||
                  (!importedLive && !draft.body.trim()) ||
                  count > MAX_CHARS ||
                  (!slimIdea && placeholdersLeft.length > 0)
                }
                onClick={save}
              >
                {t.posts.save}
              </button>
            )}
            {selected && canWrite && (
              <button
                type="button"
                disabled={busy}
                onClick={async () => {
                  const name = await askText(t.posts.saveAsTemplatePrompt);
                  if (!name) return;
                  setBusy(true);
                  setMsg({});
                  savePostAsTemplate(wsId, selected.id, { name })
                    .then(() => setMsg({ ok: t.posts.savedAsTemplate }))
                    .catch((err) => setMsg({ error: errorText(err) }))
                    .finally(() => setBusy(false));
                }}
              >
                {t.posts.saveAsTemplate}
              </button>
            )}
            {selected && !dirty && status === 'idea' && (
              <button
                type="button"
                className="primary"
                disabled={busy}
                onClick={() => {
                  void (async () => {
                    if (active.length === 0) {
                      setMsg({ error: t.posts.noActiveAccount });
                      return;
                    }
                    let accountId = selected.account_id ?? (active.length === 1 ? active[0].id : null);
                    if (!accountId) {
                      // Multi-account: confirm the first active (full picker lives on the Ideas tab).
                      if (
                        !(await askConfirm(`${t.posts.promote} — ${active[0].display_name}?`, {
                          confirmLabel: t.posts.promote,
                        }))
                      ) {
                        return;
                      }
                      accountId = active[0].id;
                    }
                    void run(async () => {
                      const draftPost = await promoteIdea(wsId, selected.id, accountId);
                      setDraft(draftFromPost(draftPost));
                      return draftPost;
                    }, t.posts.ideaPromoted);
                  })();
                }}
              >
                {t.posts.promote}
              </button>
            )}
            {selected && !dirty && status === 'draft' && requireApproval && (
              <button type="button" disabled={busy} onClick={() => run(() => postAction(wsId, selected.id, 'submit'), t.posts.submitted)}>
                {t.posts.submit}
              </button>
            )}
            {selected && !dirty && status === 'pending_approval' && canApprove && (
              <>
                <button type="button" disabled={busy} onClick={() => run(() => postAction(wsId, selected.id, 'approve'), t.posts.approved)}>
                  {t.posts.approve}
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={async () => {
                    const comment = await askText(t.posts.rejectPrompt, { multiline: true, confirmLabel: t.posts.reject });
                    if (comment) void run(() => rejectPost(wsId, selected.id, comment), t.posts.rejected);
                  }}
                >
                  {t.posts.reject}
                </button>
              </>
            )}
            {selected && !dirty && status === 'pending_approval' && !canApprove && (
              <span className="muted small">{t.posts.waitingApproval}</span>
            )}
            {selected && !dirty && canSchedule && (
              <>
                <DateTimeInput
                  value={when}
                  onChange={setWhen}
                  label={t.posts.scheduleAt}
                  zoneLabel={effectiveAudience?.time_zone ?? timeZone}
                  quickPicks={scheduleQuickPicks}
                />
                {audienceTimeNote}
                <BestTimes workspaceId={wsId} timeZone={timeZone} audienceId={effectiveAudience?.id} audienceCode={effectiveAudience?.code} onPick={setWhen} disabled={busy} />
                <button
                  type="button"
                  disabled={busy || !when}
                  onClick={async () => {
                    if (unknownOutcome && !(await askConfirm(t.posts.confirmRetry))) return;
                    void run(() => schedulePost(wsId, selected.id, when), t.posts.scheduled);
                  }}
                >
                  {t.posts.schedule}
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={async () => {
                    if (unknownOutcome && !(await askConfirm(t.posts.confirmRetry))) return;
                    if (await askConfirm(t.posts.confirmPublishNow(selected.account_name), { confirmLabel: t.posts.publishNow })) {
                      void run(() => postAction(wsId, selected.id, 'publish-now'), t.posts.queued);
                    }
                  }}
                >
                  {t.posts.publishNow}
                </button>
              </>
            )}
            {selected && !dirty && status === 'scheduled' && (
              <>
                <DateTimeInput
                  value={when}
                  onChange={setWhen}
                  label={t.posts.scheduleAt}
                  zoneLabel={effectiveAudience?.time_zone ?? timeZone}
                  quickPicks={scheduleQuickPicks}
                />
                {audienceTimeNote}
                <BestTimes workspaceId={wsId} timeZone={timeZone} audienceId={effectiveAudience?.id} audienceCode={effectiveAudience?.code} onPick={setWhen} disabled={busy} />
                <button
                  type="button"
                  disabled={busy || !when}
                  onClick={() => run(() => schedulePost(wsId, selected.id, when), t.posts.rescheduled)}
                >
                  {t.posts.reschedule}
                </button>
              </>
            )}
            {selected && status === 'scheduled' && (
              <button type="button" disabled={busy} onClick={() => run(() => postAction(wsId, selected.id, 'unschedule'), t.posts.unscheduled)}>
                {t.posts.unschedule}
              </button>
            )}
            {selected &&
              status &&
              ['idea', 'draft', 'pending_approval', 'approved', 'failed'].includes(status) && (
              <button
                type="button"
                className="link danger"
                disabled={busy}
                onClick={async () => {
                  if (await askConfirm(t.posts.confirmDelete, { confirmLabel: t.posts.delete, danger: true })) {
                    void run(async () => {
                      await deletePost(wsId, selected.id);
                      replaceUrl(sectionUrl('posts'));
                      setSelected(null);
                      setDraft(emptyDraft(active[0]?.id ?? ''));
                    }, t.posts.deleted);
                  }
                }}
              >
                {t.posts.delete}
              </button>
            )}
          </div>
        )}
        {selected?.status === 'published' && <MetricsPanel workspaceId={wsId} postId={selected.id} canWrite={canWrite} />}
        {selected && (
          <p className="muted small">
            {t.posts.versions(selected.version_count)}{' '}
            <button type="button" className="link" onClick={() => setShowHistory(true)}>
              {t.posts.history}
            </button>{' '}
            · {t.posts.timeZoneNote(timeZone)}
          </p>
        )}
      </section>
      {showHistory && selected && (
        <HistoryPanel
          workspaceId={wsId}
          post={selected}
          timeZone={timeZone}
          canRestore={canRestoreVersion && canWrite}
          restoreHint={restoreHint}
          onRestored={(p) => {
            setSelected(p);
            setDraft(draftFromPost(p));
            setMsg({ ok: t.posts.restored });
            load();
          }}
          onClose={() => setShowHistory(false)}
        />
      )}
      {showTemplates && (
        <TemplatePicker
          workspaceId={wsId}
          onPick={({ body, link, campaign_id, leftovers }) => {
            setDraft((d) => ({ ...d, body, link, media: [] }));
            setNewCampaignId(campaign_id ?? '');
            setPlaceholdersLeft(leftovers);
            setMsg(leftovers.length ? { error: t.posts.placeholdersRemain(leftovers) } : { ok: t.posts.fromTemplateOk });
          }}
          onClose={() => setShowTemplates(false)}
        />
      )}
      {showLinkImport && (
        <LinkImport
          workspaceId={wsId}
          onCancel={() => setShowLinkImport(false)}
          onImported={(postId, created, planningFailed) => {
            setShowLinkImport(false);
            load();
            getPost(wsId, postId)
              .then((p) => {
                setSelected(p);
                setView('editor');
                setMsg({
                  ok: created ? t.linkImport.created : t.linkImport.matched,
                  error: planningFailed ? t.linkImport.planningNotSet : undefined,
                });
              })
              .catch((e) => setMsg({ error: errorText(e) }));
          }}
        />
      )}
    </div>
  );
}
