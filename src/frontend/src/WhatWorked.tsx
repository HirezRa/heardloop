import { useEffect, useId, useState } from 'react';
import { getWhatWorked, type WhatWorked as Data, type WhatWorkedLine } from './api';
import { formatDate } from './dates';
import { ratePercent } from './hookText';
import { t } from './i18n';
import { displaySnippet } from './postText';
import { hourRange } from './whatWorkedText';

function subject(line: WhatWorkedLine, block: number): string {
  if (line.kind === 'trait') return t.whatWorked.traits[line.key] ?? line.key;
  if (line.kind === 'media') return t.whatWorked.media[line.key] ?? line.key;
  const range = hourRange(line.key, block);
  return range ? t.whatWorked.hour(range[0], range[1]) : line.key;
}

/**
 * "What worked" (#90): per audience, patterns from the workspace's own numbers over 30 or 90 days. Every line
 * is labelled "worth testing"; below the minimum sample the section says there is not enough data yet.
 */
export default function WhatWorked({
  workspaceId,
  windowDays,
  reloadKey,
  onOpenPost,
}: {
  workspaceId: string;
  windowDays: number;
  reloadKey: number;
  onOpenPost: (postId: string) => void;
}) {
  const titleId = useId();
  const [days, setDays] = useState<30 | 90>(90);
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    let alive = true;
    setError('');
    getWhatWorked(workspaceId, days, windowDays)
      .then((d) => alive && setData(d))
      .catch(() => alive && setError(t.errors.generic));
    return () => {
      alive = false;
    };
  }, [workspaceId, days, windowDays, reloadKey]);

  return (
    <section className="card what-worked" aria-labelledby={titleId}>
      <div className="row-between">
        <h2 id={titleId}>{t.whatWorked.title}</h2>
        <div className="segmented" role="group" aria-label={t.whatWorked.period}>
          {([30, 90] as const).map((n) => (
            <button key={n} type="button" aria-pressed={days === n} onClick={() => setDays(n)}>
              {t.whatWorked.lastDays(n)}
            </button>
          ))}
        </div>
      </div>
      <p className="muted small">{t.whatWorked.hint}</p>
      {error && (
        <p className="error small" role="alert">
          {error}
        </p>
      )}
      {!data && !error && <p className="muted small">{t.whatWorked.loading}</p>}
      {data && data.sections.length === 0 && <p className="muted small">{t.whatWorked.noPosts}</p>}
      {data &&
        data.sections.map((s) => (
          <div key={s.audience_id ?? 'none'} className="what-worked-section">
            <h3 className="what-worked-audience">
              {s.audience_code ? <bdi dir="ltr">{s.audience_code}</bdi> : t.whatWorked.noAudience}
              <span className="muted small"> · {t.whatWorked.measured(s.measured, s.posts)}</span>
            </h3>
            {!s.enough ? (
              <p className="muted small">{t.whatWorked.notEnough(s.measured, data.min_measured)}</p>
            ) : (
              <>
                {s.lines.length === 0 ? (
                  <p className="muted small">{t.whatWorked.noLines}</p>
                ) : (
                  <ul className="what-worked-lines">
                    {s.lines.map((line) => (
                      <li key={`${line.kind}-${line.key}`}>
                        <span className="badge what-worked-tag">{t.whatWorked.worthTesting}</span>{' '}
                        {t.whatWorked.line(
                          subject(line, data.hour_block),
                          ratePercent(line.avg_engagement_rate) ?? '-',
                          line.posts,
                          ratePercent(line.baseline_rate) ?? '-',
                        )}
                      </li>
                    ))}
                  </ul>
                )}
                <p className="muted small what-worked-top-title">{t.whatWorked.topPosts}</p>
                <ol className="what-worked-top">
                  {s.top_posts.map((p) => (
                    <li key={p.post_id}>
                      <button type="button" className="link" onClick={() => onOpenPost(p.post_id)}>
                        <span dir="auto">{displaySnippet(p.snippet, true).text}</span>
                      </button>{' '}
                      <span className="muted small">
                        <bdi dir="ltr">{formatDate(p.published_at)}</bdi> · {ratePercent(p.engagement_rate)}
                      </span>
                    </li>
                  ))}
                </ol>
              </>
            )}
          </div>
        ))}
    </section>
  );
}
