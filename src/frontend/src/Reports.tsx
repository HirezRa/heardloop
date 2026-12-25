import { useEffect, useId, useMemo, useRef, useState } from 'react';
import {
  ApiError,
  getPost,
  getReport,
  importMetricsExport,
  listAudiences,
  listCampaigns,
  reportCsvUrl,
  type Audience,
  type Campaign,
  type Me,
  type Report,
  type ReportBucket,
  type ReportClock,
  type ReportFilter,
  type ReportTimeGroup,
} from './api';
import { weekendLabel } from './AudienceSettings';
import { DateInput } from './DateInputs';
import { formatDate, formatDay } from './dates';
import { DIR, LOCALE, t } from './i18n';
import { displaySnippet } from './postText';
import { CreateFromExport, importErrorText } from './ImportExport';
import { barTooFew, bucketMetric, type ReportBarMetric } from './reportBars';
import { truncateCodePoints } from './textCut';
import ShowMore, { SHOW_FIRST } from './ShowMore';
import WhatWorked from './WhatWorked';
import { currentMembership } from './workspace';

/** One file of a bulk import. `needs_post`: the post is not in Heardloop; waiting for the user's decision. */
interface FileResult {
  key: number;
  name: string;
  state: 'working' | 'matched' | 'created' | 'skipped' | 'needs_post' | 'failed';
  file: File;
  postId?: string;
  snippet?: string;
  shareId?: string;
  error?: string;
}

const snippetOf = (body: string) => truncateCodePoints(body.split(/\s+/).join(' ').trim(), 80);

const METRIC_PREF_KEY = 'heardloop.reportBarMetric';

function loadBarMetric(): ReportBarMetric {
  try {
    const v = localStorage.getItem(METRIC_PREF_KEY);
    if (v === 'impressions' || v === 'engagement_rate') return v;
  } catch {
    /* private mode */
  }
  return 'engagement_rate';
}

/** A report post's text; the server sends "" for an imported post without text, so show the placeholder. */
function SnippetText({ snippet }: { snippet: string }) {
  const shown = displaySnippet(snippet, true);
  return (
    <span dir="auto" className={shown.placeholder ? 'muted' : undefined}>
      {shown.text}
    </span>
  );
}

function isoDay(d: Date): string {
  const p = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

const PRESETS: { id: string; days: number }[] = [
  { id: '30', days: 30 },
  { id: '90', days: 90 },
  { id: '180', days: 180 },
  { id: '365', days: 365 },
];

/** Measurement age the posts are compared at; 0 = each post's latest measurement. */
const WINDOWS = [7, 14, 30, 0];

/** Horizontal bars; empty buckets show a dash, small samples are flagged. */
function Bars({
  buckets,
  label,
  metric,
  value,
  format = (v) => v.toLocaleString(),
}: {
  buckets: ReportBucket[];
  label: (b: ReportBucket) => string;
  /** Shared weekday/hour/media/audience measure. Omit when `value` is set (e.g. campaign totals). */
  metric?: ReportBarMetric;
  value?: (b: ReportBucket) => number;
  format?: (v: number) => string;
}) {
  const values: (number | null)[] = buckets.map((b) => {
    if (metric) return bucketMetric(b, metric);
    return value ? value(b) : 0;
  });
  const max = Math.max(1e-9, ...values.map((v) => v ?? 0));
  const formatValue = (v: number) => {
    if (metric === 'engagement_rate') return `${(v * 100).toFixed(1)}%`;
    if (metric === 'impressions') return v.toLocaleString();
    return format(v);
  };
  const [all, setAll] = useState(false);
  const listId = useId();
  return (
    <>
    <div className="bars" id={listId}>
      {buckets.map((b, i) => {
        if (!all && i >= SHOW_FIRST) return null;
        const v = values[i];
        const empty = metric ? v === null : b.posts === 0;
        const few = barTooFew(b);
        const shown = empty ? '—' : formatValue(v ?? 0);
        const nLabel = `n=${b.posts}`;
        const titleParts = [
          `${label(b)}: ${shown}`,
          nLabel,
          few ? t.reports.tooFewPosts : null,
          b.weekend ? t.reports.weekend : null,
        ].filter(Boolean);
        return (
          <div
            key={b.key}
            className={`bar-row${b.weekend ? ' weekend' : ''}${empty ? ' empty' : ''}${few ? ' too-few' : ''}`}
            title={titleParts.join(' · ')}
          >
            <span className="bar-label">
              <span className="bar-name" dir="auto">
                {label(b)}
              </span>
              <span className="bar-n muted" dir="ltr">
                ({nLabel})
              </span>
            </span>
            <span className="bar-track">
              <span
                className={`bar-fill${empty ? ' muted-fill' : ''}`}
                style={{ width: empty ? '0%' : `${((v ?? 0) / max) * 100}%` }}
              />
            </span>
            <span className={`bar-value${empty || few ? ' muted' : ''}`} dir="ltr">
              {shown}
              {few ? (
                <span className="bar-few" title={t.reports.tooFewPosts}>
                  {' '}
                  · {t.reports.tooFewShort}
                </span>
              ) : null}
            </span>
          </div>
        );
      })}
    </div>
    <ShowMore total={buckets.length} expanded={all} onToggle={() => setAll((x) => !x)} controls={listId} />
    </>
  );
}

/**
 * Weekday or hour as a table: one row per day/hour, one column per audience clock. Audiences are never averaged
 * together, so each column scales its own bars. Small samples get a "*" (not only a grey colour).
 */
function TimeTable({
  groups,
  rows,
  allKeys,
  rowLabel,
  rowHeader,
  metric,
  groupLabel,
}: {
  groups: ReportTimeGroup[];
  rows: (g: ReportTimeGroup) => ReportBucket[];
  /** Every day / hour in display order; by default only those with posts show, at most SHOW_FIRST. */
  allKeys: string[];
  rowLabel: (key: string) => string;
  rowHeader: string;
  metric: ReportBarMetric;
  groupLabel: (g: ReportTimeGroup) => string;
}) {
  const cols = groups.map((g) => {
    const byKey = new Map(rows(g).map((b) => [b.key, b]));
    const max = Math.max(1e-9, ...rows(g).map((b) => bucketMetric(b, metric) ?? 0));
    return { g, byKey, max };
  });
  const fmt = (v: number) => (metric === 'engagement_rate' ? `${(v * 100).toFixed(1)}%` : Math.round(v).toLocaleString());
  const [all, setAll] = useState(false);
  const tableId = useId();
  const active = allKeys.filter((k) => cols.some(({ byKey }) => (byKey.get(k)?.posts ?? 0) > 0));
  const rowKeys = all ? allKeys : active.slice(0, SHOW_FIRST);
  return (
    <>
    <div className="table-wrap">
      <table className="table time-table" id={tableId}>
        <thead>
          <tr>
            <th scope="col">{rowHeader}</th>
            {cols.map(({ g }) => (
              <th key={g.key} scope="col" dir="auto">
                {groupLabel(g)} <span className="muted small">({t.reports.postsCount(g.posts)})</span>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rowKeys.map((key) => (
            <tr key={key}>
              <th scope="row">{rowLabel(key)}</th>
              {cols.map(({ g, byKey, max }) => {
                const b = byKey.get(key);
                const v = b ? bucketMetric(b, metric) : null;
                const few = !!b && barTooFew(b);
                return (
                  <td key={g.key} className={`${b?.weekend ? 'weekend' : ''}${few ? ' too-few' : ''}`}>
                    {v === null ? (
                      <span className="muted">—</span>
                    ) : (
                      <span className="cell-bar">
                        <span className="bar-track">
                          <span className="bar-fill" style={{ width: `${(v / max) * 100}%` }} />
                        </span>
                        <span className="cell-value" dir="ltr">
                          {fmt(v)}
                          {few ? '*' : ''}
                        </span>
                        <span className="muted small" dir="ltr">
                          n={b?.posts}
                        </span>
                      </span>
                    )}
                    {b?.weekend && <span className="visually-hidden"> ({t.reports.weekend})</span>}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
    <ShowMore total={allKeys.length} expanded={all} onToggle={() => setAll((x) => !x)} controls={tableId} />
    </>
  );
}

const TREND_HEIGHT = 190;
const TREND_PAD = { top: 18, bottom: 28, side: 46 };

/** A round upper bound for an axis (1, 2, 5 x 10^n; at least 2) so the gridline values read cleanly. */
function niceCeil(v: number): number {
  if (v <= 2) return 2;
  const p = 10 ** Math.floor(Math.log10(v));
  const n = v / p;
  return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * p;
}

/**
 * Week-by-week impressions and engagement, inline SVG drawn at its real pixel size so the 0.75rem labels stay
 * 0.75rem. Three gridlines (0, half, top); each series has its own scale: impressions on the right in
 * right-to-left layouts and on the left otherwise, engagement on the other side. One week is shown as a
 * centred pair of dots with their values; two or more weeks are joined by lines.
 */
function Trend({ buckets }: { buckets: ReportBucket[] }) {
  const wrap = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(600);
  const empty = buckets.length === 0;
  const [labelPx, setLabelPx] = useState(13);
  useEffect(() => {
    const el = wrap.current;
    if (!el) return;
    const update = () => {
      setWidth(Math.max(280, Math.round(el.clientWidth)));
      const rootFs = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
      setLabelPx(rootFs * 0.8125);
      el.style.setProperty('--chart-fs', `${rootFs * 0.8125}px`);
    };
    update();
    const observer = new ResizeObserver(update);
    observer.observe(el);
    return () => observer.disconnect();
  }, [empty]);
  if (empty) return <p className="muted small">{t.reports.noData}</p>;

  const h = TREND_HEIGHT;
  const left = TREND_PAD.side;
  const right = width - TREND_PAD.side;
  const base = h - TREND_PAD.bottom;
  const top = TREND_PAD.top;
  const compact = new Intl.NumberFormat(LOCALE === 'he' ? 'he-IL' : 'en-GB', { notation: 'compact', maximumFractionDigits: 1 });
  const maxImp = niceCeil(Math.max(...buckets.map((b) => b.impressions)));
  const maxEng = niceCeil(Math.max(...buckets.map((b) => b.engagement)));
  const single = buckets.length === 1;
  const x = (i: number) => (single ? (left + right) / 2 : left + (i * (right - left)) / (buckets.length - 1));
  const y = (v: number, max: number) => base - (v / max) * (base - top);
  const path = (pick: (b: ReportBucket) => number, max: number) =>
    buckets.map((b, i) => `${i === 0 ? 'M' : 'L'}${x(i).toFixed(1)},${y(pick(b), max).toFixed(1)}`).join(' ');
  const impOnRight = DIR === 'rtl';
  const steps = [0, 0.5, 1];
  const scale = (max: number, onRight: boolean) =>
    steps.map((s) => (
      <text
        key={s}
        x={onRight ? right + 6 : left - 6}
        y={y(s * max, max)}
        dy="0.32em"
        textAnchor={onRight ? 'start' : 'end'}
        className="scale"
        fontSize={labelPx}
      >
        {compact.format(s * max)}
      </text>
    ));
  // With a single week the two dots would sit on top of each other (each series is scaled to its own top).
  const dotX = (i: number, offset: number) => x(i) + (single ? offset : 0);
  const every = Math.ceil(buckets.length / 12);
  return (
    <div className="trend" ref={wrap}>
      <svg width={width} height={h} viewBox={`0 0 ${width} ${h}`} role="img" aria-label={t.reports.trend} className="trend-svg">
        {steps.map((s) => (
          <line key={s} x1={left} y1={y(s * maxImp, maxImp)} x2={right} y2={y(s * maxImp, maxImp)} className={s === 0 ? 'axis' : 'grid'} />
        ))}
        {scale(maxImp, impOnRight)}
        {scale(maxEng, !impOnRight)}
        {!single && <path d={path((b) => b.impressions, maxImp)} className="line-imp" />}
        {!single && <path d={path((b) => b.engagement, maxEng)} className="line-eng" />}
        {buckets.map((b, i) => (
          <g key={b.key}>
            <circle cx={dotX(i, -9)} cy={y(b.impressions, maxImp)} r={3.5} className="dot-imp">
              <title>{`${b.key}: ${b.impressions.toLocaleString()} ${t.reports.impressions}`}</title>
            </circle>
            <circle cx={dotX(i, 9)} cy={y(b.engagement, maxEng)} r={3.5} className="dot-eng">
              <title>{`${b.key}: ${b.engagement.toLocaleString()} ${t.reports.engagement}`}</title>
            </circle>
            {single && (
              <>
                <text x={dotX(i, -9) - 8} y={y(b.impressions, maxImp)} dy="0.32em" textAnchor="end" className="value" fontSize={labelPx}>
                  {b.impressions.toLocaleString()}
                </text>
                <text x={dotX(i, 9) + 8} y={y(b.engagement, maxEng)} dy="0.32em" textAnchor="start" className="value" fontSize={labelPx}>
                  {b.engagement.toLocaleString()}
                </text>
              </>
            )}
            {(buckets.length <= 12 || i % every === 0) && (
              <text x={x(i)} y={h - 8} textAnchor="middle" className="tick" fontSize={labelPx}>
                {b.key.slice(5)}
              </text>
            )}
          </g>
        ))}
      </svg>
      <div className="legend small">
        <span className="swatch-line imp" /> {t.reports.impressions}
        <span className="swatch-line eng" /> {t.reports.engagement}
      </div>
      {/* The exact values without hovering a dot: readable by keyboard, touch and screen readers. */}
      <details className="trend-data">
        <summary>{t.ux.chartData}</summary>
        <div className="table-wrap">
          <table className="table small">
            <caption className="visually-hidden">{t.reports.trend}</caption>
            <thead>
              <tr>
                <th scope="col">{t.ux.chartPeriod}</th>
                <th scope="col">{t.reports.impressions}</th>
                <th scope="col">{t.reports.engagement}</th>
              </tr>
            </thead>
            <tbody>
              {buckets.map((b) => (
                <tr key={b.key}>
                  <td>
                    <span dir="ltr">{b.key}</span>
                  </td>
                  <td>{b.impressions.toLocaleString()}</td>
                  <td>{b.engagement.toLocaleString()}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  );
}

export default function Reports({ me, onOpenPost }: { me: Me; onOpenPost: (postId: string) => void }) {
  const wsId = currentMembership(me)?.workspace_id ?? '';
  const [preset, setPreset] = useState('90');
  const [start, setStart] = useState<string | null>(null);
  const [end, setEnd] = useState<string | null>(null);
  const [campaignId, setCampaignId] = useState('');
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [audienceId, setAudienceId] = useState('');
  const [audiences, setAudiences] = useState<Audience[]>([]);
  const [windowDays, setWindowDays] = useState(7);
  const [clock, setClock] = useState<ReportClock>('audience');
  const [barMetric, setBarMetric] = useState<ReportBarMetric>(loadBarMetric);
  const [report, setReport] = useState<Report | null>(null);
  const [allTop, setAllTop] = useState(false);
  const [allUnmeasured, setAllUnmeasured] = useState(false);

  const chooseBarMetric = (m: ReportBarMetric) => {
    setBarMetric(m);
    try {
      localStorage.setItem(METRIC_PREF_KEY, m);
    } catch {
      /* private mode */
    }
  };
  const [error, setError] = useState('');
  const [reloadKey, setReloadKey] = useState(0);
  const role = currentMembership(me)?.role;
  const canWrite = role === 'owner' || role === 'editor' || role === 'approver';
  const [importOpen, setImportOpen] = useState(false);
  const [results, setResults] = useState<FileResult[]>([]);
  const [importing, setImporting] = useState(false);
  const [dragging, setDragging] = useState(false);
  const picker = useRef<HTMLInputElement>(null);
  const nextKey = useRef(1);

  const patch = (key: number, change: Partial<FileResult>) =>
    setResults((all) => all.map((r) => (r.key === key ? { ...r, ...change } : r)));

  /** Sends one file at a time (the server matches and stores each export on its own). */
  async function importOne(item: FileResult, create?: { accountId: string; text: string }) {
    patch(item.key, { state: 'working', error: undefined });
    try {
      const res = await importMetricsExport(wsId, item.file, {
        createMissing: Boolean(create),
        accountId: create?.accountId,
        text: create?.text,
      });
      patch(item.key, { state: res.created ? 'created' : 'matched', postId: res.post_id });
      getPost(wsId, res.post_id)
        .then((p) => patch(item.key, { snippet: snippetOf(p.body) }))
        .catch(() => undefined);
    } catch (err) {
      if (err instanceof ApiError && err.detail === 'already_imported') patch(item.key, { state: 'skipped' });
      else if (err instanceof ApiError && err.detail === 'post_not_found' && !create)
        patch(item.key, { state: 'needs_post', shareId: String(err.info?.share_id ?? '') });
      else patch(item.key, { state: 'failed', error: importErrorText(err) });
    }
  }

  async function importFiles(files: File[]) {
    if (files.length === 0) return;
    const items: FileResult[] = files.map((file) => ({ key: nextKey.current++, name: file.name, state: 'working', file }));
    setResults((all) => [...items, ...all]);
    setImporting(true);
    for (const item of items) await importOne(item);
    setImporting(false);
    setReloadKey((k) => k + 1);
  }

  async function createMissing(accountId: string, text: string) {
    setImporting(true);
    for (const item of results.filter((r) => r.state === 'needs_post')) await importOne(item, { accountId, text });
    setImporting(false);
    setReloadKey((k) => k + 1);
  }

  const pickFiles = (list: FileList | null) => {
    const files = Array.from(list ?? []).filter((f) => f.name.toLowerCase().endsWith('.xlsx'));
    void importFiles(files);
    if (picker.current) picker.current.value = '';
  };

  const range = useMemo(() => {
    if (preset === 'custom') return { start, end };
    const days = PRESETS.find((p) => p.id === preset)?.days ?? 90;
    const to = new Date();
    const from = new Date(to.getFullYear(), to.getMonth(), to.getDate() - (days - 1));
    return { start: isoDay(from), end: isoDay(to) };
  }, [preset, start, end]);

  useEffect(() => {
    if (!wsId) return;
    listCampaigns(wsId, true).then(setCampaigns).catch(() => setCampaigns([]));
    listAudiences(wsId).then(setAudiences).catch(() => setAudiences([]));
  }, [wsId]);

  const filter: ReportFilter = useMemo(
    () => ({
      start: range.start,
      end: range.end,
      campaignId: campaignId || undefined,
      audienceId: audienceId || undefined,
      windowDays,
      clock,
    }),
    [range.start, range.end, campaignId, audienceId, windowDays, clock],
  );

  useEffect(() => {
    if (!wsId || !range.start || !range.end) return;
    let cancelled = false;
    getReport(wsId, filter)
      .then((r) => {
        if (!cancelled) {
          setReport(r);
          setError('');
        }
      })
      .catch(() => !cancelled && setError(t.errors.generic));
    return () => {
      cancelled = true;
    };
  }, [wsId, filter, range.start, range.end, reloadKey]);

  if (!wsId) return <p className="muted">{t.settings.noWorkspace}</p>;

  const weekday = new Intl.DateTimeFormat(LOCALE === 'he' ? 'he-IL' : 'en-GB', { weekday: 'short' });
  // Buckets are keyed 0 = Monday; build a date on a known Monday for the label.
  const weekdayLabel = (key: string) => weekday.format(new Date(2024, 0, 1 + Number(key)));
  const pct = (v: number | null) => (v === null ? '-' : `${(v * 100).toFixed(1)}%`);
  const audienceLabel = (b: ReportBucket) => (b.key === 'none' ? t.reports.noAudience : (b.label ?? b.key));
  /** Column head of the weekday/hour tables: audience code and city of its zone ("IL · Jerusalem"). */
  const timeGroupLabel = (g: ReportTimeGroup) =>
    g.key === 'workspace'
      ? t.reports.workspaceClock(g.time_zone)
      : `${g.key === 'none' ? t.reports.noAudience : (g.label ?? g.key)} · ${g.time_zone.split('/').pop()?.replace(/_/g, ' ')}`;
  return (
    <div className="reports">
      <div className="filters">
        <div className="segmented" role="group" aria-label={t.reports.range}>
          {PRESETS.map((p) => (
            <button key={p.id} type="button" aria-pressed={preset === p.id} onClick={() => setPreset(p.id)}>
              {t.reports.lastDays(p.days)}
            </button>
          ))}
          <button type="button" aria-pressed={preset === 'custom'} onClick={() => setPreset('custom')}>
            {t.reports.custom}
          </button>
        </div>
        {preset === 'custom' && (
          <>
            <DateInput value={start} onChange={setStart} label={t.settings.filterFrom} />
            <DateInput value={end} onChange={setEnd} min={start ?? undefined} label={t.settings.filterTo} />
          </>
        )}
        <select value={campaignId} onChange={(e) => setCampaignId(e.target.value)} aria-label={t.posts.campaign}>
          <option value="">{t.reports.allCampaigns}</option>
          {campaigns.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
        {audiences.length > 0 && (
          <select value={audienceId} onChange={(e) => setAudienceId(e.target.value)} aria-label={t.posts.audience}>
            <option value="">{t.reports.allAudiences}</option>
            {audiences.map((a) => (
              <option key={a.id} value={a.id}>
                {a.code} · {a.name}
              </option>
            ))}
          </select>
        )}
        <label className="window">
          {t.reports.window}
          <select value={windowDays} onChange={(e) => setWindowDays(Number(e.target.value))}>
            {WINDOWS.map((w) => (
              <option key={w} value={w}>
                {w === 0 ? t.reports.windowLatest : t.reports.windowDays(w)}
              </option>
            ))}
          </select>
        </label>
        <div className="segmented" role="group" aria-label={t.reports.clock}>
          <button type="button" aria-pressed={clock === 'audience'} onClick={() => setClock('audience')} title={t.reports.clockAudienceHint}>
            {t.reports.clockAudience}
          </button>
          <button type="button" aria-pressed={clock === 'workspace'} onClick={() => setClock('workspace')} title={t.reports.clockWorkspaceHint}>
            {t.reports.clockWorkspace}
          </button>
        </div>
        {range.start && range.end && (
          <a className="link" href={reportCsvUrl(wsId, filter)} download>
            {t.reports.exportCsv}
          </a>
        )}
        {canWrite && (
          <button type="button" className="link" aria-expanded={importOpen} onClick={() => setImportOpen((o) => !o)}>
            {t.reports.importButton}
          </button>
        )}
      </div>
      {importOpen && canWrite && (
        <section className="card import-panel">
          <h2>{t.reports.importTitle}</h2>
          <p className="muted small">{t.metrics.importHelp}</p>
          <div
            className={dragging ? 'dropzone dragging' : 'dropzone'}
            role="button"
            tabIndex={0}
            onClick={() => picker.current?.click()}
            onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && picker.current?.click()}
            onDragOver={(e) => {
              e.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragging(false);
              if (!importing) pickFiles(e.dataTransfer.files);
            }}
          >
            {t.reports.dropHint}
            <input
              ref={picker}
              type="file"
              multiple
              hidden
              accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
              disabled={importing}
              onChange={(e) => pickFiles(e.target.files)}
            />
          </div>
          {results.some((r) => r.state === 'needs_post') && (
            <CreateFromExport
              workspaceId={wsId}
              busy={importing}
              onConfirm={(accountId, text) => void createMissing(accountId, text)}
              onCancel={() => setResults((all) => all.filter((r) => r.state !== 'needs_post'))}
            />
          )}
          {results.length > 0 && (
            <ul className="import-results" aria-live="polite">
              {results.map((r) => (
                <li key={r.key}>
                  <span className="small" dir="ltr">{r.name}</span>{' '}
                  <span className={r.state === 'failed' ? 'error small' : r.state === 'matched' || r.state === 'created' ? 'ok small' : 'muted small'}>
                    {t.reports.importState[r.state]}
                    {r.error ? `: ${r.error}` : ''}
                  </span>{' '}
                  {r.postId && (
                    <button type="button" className="link small" onClick={() => onOpenPost(r.postId as string)}>
                      <span dir="auto">{r.snippet || t.reports.openPost}</span>
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
      {error && <p className="error">{error}</p>}
      {report && (
        <>
          <p className="muted small">
            {formatDay(report.start)} - {formatDay(report.end)} ·{' '}
            {report.time_zones.length === 1 ? t.reports.zoneOf(report.time_zones[0]) : report.time_zones.length === 0 ? t.reports.timeZone(report.time_zone) : t.reports.mixedZones}
            {report.weekend_days.length > 0 && ` · ${t.reports.weekendHint(weekendLabel(report.weekend_days))}`}
          </p>
          <p className="notice">
            {report.window_days === 0 ? t.reports.windowLatestHint : t.reports.windowHint(report.window_days)}
            {report.preliminary > 0 && ` ${t.reports.preliminary(report.preliminary, report.window_days)}`}
            {report.off_window > 0 && ` ${t.reports.offWindow(report.off_window, report.window_days, report.window_tolerance_days)}`}
          </p>
          <div className="metric-cards wide">
            <div className="metric-card">
              <span className="metric-value">{report.totals.posts}</span>
              <span className="muted small">{t.reports.published}</span>
            </div>
            <div className="metric-card">
              <span className="metric-value">{report.totals.measured}</span>
              <span className="muted small">{t.reports.measured}</span>
            </div>
            <div className="metric-card">
              <span className="metric-value" dir="ltr">{report.totals.impressions.toLocaleString()}</span>
              <span className="muted small">{t.reports.impressions}</span>
            </div>
            <div className="metric-card">
              <span className="metric-value" dir="ltr">{report.totals.engagement.toLocaleString()}</span>
              <span className="muted small">{t.reports.engagement}</span>
            </div>
            <div className="metric-card">
              <span className="metric-value" dir="ltr">{pct(report.totals.avg_engagement_rate)}</span>
              <span className="muted small">{t.reports.avgRate}</span>
            </div>
            {report.totals.members_reached > 0 && (
              <div className="metric-card">
                <span className="metric-value" dir="ltr">{report.totals.members_reached.toLocaleString()}</span>
                <span className="muted small">{t.reports.membersReached}</span>
              </div>
            )}
            {report.totals.followers_gained > 0 && (
              <div className="metric-card">
                <span className="metric-value" dir="ltr">{report.totals.followers_gained.toLocaleString()}</span>
                <span className="muted small">{t.reports.followersGained}</span>
              </div>
            )}
          </div>
          {report.totals.posts > 0 && report.totals.measured === 0 && <p className="banner">{t.reports.noMetricsYet}</p>}

          <section className="card">
            <h2>{t.reports.trend}</h2>
            <Trend buckets={report.trend} />
          </section>

          <section className="card">
            <div className="row-between">
              <h2>{t.reports.topPosts}</h2>
              <ShowMore total={report.top_posts.length} expanded={allTop} onToggle={() => setAllTop((v) => !v)} controls="top-posts" />
            </div>
            {report.top_posts.length === 0 ? (
              <p className="muted small">{t.reports.noData}</p>
            ) : (
              <div className="table-wrap">
                <table className="table top-table" id="top-posts">
                  <thead>
                    <tr>
                      <th scope="col" className="num">#</th>
                      <th scope="col">{t.reports.colPost}</th>
                      <th scope="col">{t.reports.colPublished}</th>
                      <th scope="col">{t.reports.colAudience}</th>
                      <th scope="col" className="num">{t.reports.impressions}</th>
                      <th scope="col" className="num">{t.reports.engagement}</th>
                      <th scope="col" className="num">{t.reports.metricEngagementRate}</th>
                      <th scope="col">{t.reports.colMeasured}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(allTop ? report.top_posts : report.top_posts.slice(0, SHOW_FIRST)).map((p, i) => (
                      <tr key={p.post_id}>
                        <td className="num muted">{i + 1}</td>
                        <td className="top-post">
                          <button type="button" className="link" onClick={() => onOpenPost(p.post_id)}>
                            <SnippetText snippet={p.snippet} />
                          </button>
                          {(p.preliminary || p.off_window) && (
                            <span className="muted small">
                              {p.preliminary ? t.reports.preliminaryTag : ''}
                              {p.preliminary && p.off_window ? ' · ' : ''}
                              {p.off_window ? `⚠ ${t.reports.offWindowTag}` : ''}
                            </span>
                          )}
                        </td>
                        <td className="nowrap">
                          <bdi dir="ltr">{formatDate(p.published_at)}</bdi>
                        </td>
                        <td className="nowrap">
                          <bdi dir="ltr">{p.audience_code ?? '—'}</bdi>
                        </td>
                        <td className="num">{p.impressions?.toLocaleString() ?? '—'}</td>
                        <td className="num">{p.engagement.toLocaleString()}</td>
                        <td className="num">{pct(p.engagement_rate)}</td>
                        <td className="nowrap">
                          {p.measured_age_days === null ? '—' : t.reports.windowDays(Math.round(p.measured_age_days))}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <WhatWorked workspaceId={wsId} windowDays={windowDays} reloadKey={reloadKey} onOpenPost={onOpenPost} />

          {/* Everything below follows the bar metric chosen here. */}
          <div className="report-metric-switch" role="group" aria-label={t.reports.barMetric}>
            <span className="muted small">{t.reports.barMetric}</span>
            <div className="segmented">
              <button
                type="button"
                aria-pressed={barMetric === 'engagement_rate'}
                onClick={() => chooseBarMetric('engagement_rate')}
              >
                {t.reports.metricEngagementRate}
              </button>
              <button
                type="button"
                aria-pressed={barMetric === 'impressions'}
                onClick={() => chooseBarMetric('impressions')}
              >
                {t.reports.metricImpressions}
              </button>
            </div>
          </div>

          <div className="report-grid">
            <section className="card">
              <h2>{t.reports.byCampaign}</h2>
              <Bars buckets={[...report.by_campaign].sort((a, b) => b.engagement - a.engagement)} value={(b) => b.engagement} label={(b) => b.label ?? t.reports.noCampaign} />
            </section>
            {(audiences.length > 0 || report.by_audience.length > 1) && (
              <section className="card">
                <h2>{t.reports.byAudience}</h2>
                <Bars buckets={report.by_audience} metric={barMetric} label={audienceLabel} />
                <p className="muted small">{t.reports.audienceHint}</p>
              </section>
            )}
            <section className="card">
              <h2>{t.reports.byMedia}</h2>
              <Bars
                buckets={report.by_media}
                metric={barMetric}
                label={(b) => t.reports.media[b.key as 'none' | 'image' | 'video' | 'link']}
              />
            </section>
          </div>

          <section className="card">
            <h2>{t.reports.whenToPost}</h2>
            {report.by_time.length === 0 ? (
              <p className="muted small">{t.reports.noData}</p>
            ) : (
              <>
                <div className="time-tables">
                  <div>
                    <h3>{t.reports.byWeekday}</h3>
                    <TimeTable
                      groups={report.by_time}
                      rows={(g) => g.by_weekday}
                      allKeys={LOCALE === 'he' ? ['6', '0', '1', '2', '3', '4', '5'] : ['0', '1', '2', '3', '4', '5', '6']}
                      rowLabel={weekdayLabel}
                      rowHeader={t.reports.colDay}
                      metric={barMetric}
                      groupLabel={timeGroupLabel}
                    />
                  </div>
                  <div>
                    <h3>{t.reports.byHour}</h3>
                    <TimeTable
                      groups={report.by_time}
                      rows={(g) => g.by_hour}
                      allKeys={Array.from({ length: 24 }, (_, h) => String(h))}
                      rowLabel={(k) => `${k.padStart(2, '0')}:00`}
                      rowHeader={t.reports.colHour}
                      metric={barMetric}
                      groupLabel={timeGroupLabel}
                    />
                  </div>
                </div>
                <p className="muted small">
                  {barMetric === 'engagement_rate' ? t.reports.rateHint : t.reports.impressionsHint}{' '}
                  {report.by_time.length > 1 ? t.reports.timeTableHint : ''}{' '}
                  {clock === 'audience' ? t.reports.clockAudienceHint : t.reports.clockWorkspaceHint}
                </p>
                <p className="muted small">{t.reports.tooFewLegend}</p>
              </>
            )}
          </section>

          {report.unmeasured.length > 0 && (
            <details className="card unmeasured">
              <summary>
                <h2>
                  {t.reports.unmeasured} ({report.unmeasured.length})
                </h2>
              </summary>
              <ul className="top-list" id="unmeasured-posts">
                {(allUnmeasured ? report.unmeasured : report.unmeasured.slice(0, SHOW_FIRST)).map((p) => (
                  <li key={p.post_id}>
                    <button type="button" className="link" onClick={() => onOpenPost(p.post_id)}>
                      <SnippetText snippet={p.snippet} />
                    </button>
                    <span className="muted small" dir="ltr">{formatDate(p.published_at)}</span>
                  </li>
                ))}
              </ul>
              <ShowMore
                total={report.unmeasured.length}
                expanded={allUnmeasured}
                onToggle={() => setAllUnmeasured((v) => !v)}
                controls="unmeasured-posts"
              />
            </details>
          )}
        </>
      )}
    </div>
  );
}
