import { t } from './i18n';
import { prePublishWarnings, type PrePublishOptions, type PrePublishWarning } from './prePublish';

function label(w: PrePublishWarning): string {
  const p = t.prePublish;
  switch (w.code) {
    case 'hook_see_more':
      return p.hookSeeMore;
    case 'hashtags_few':
      return p.hashtagsFew(w.count);
    case 'hashtags_many':
      return p.hashtagsMany(w.count);
    case 'link_in_body':
      return p.linkInBody;
    case 'never_say':
      return p.neverSay(w.words.join(', '));
    case 'mixed_direction':
      return p.mixedDirection(w.lines);
    case 'unknown_number':
      return p.unknownNumber(w.numbers.join(', '));
    case 'foreign_script':
      return p.foreignScript(w.words.join(', '));
  }
}

/** Live warning list before submit / schedule / publish. Never blocks the action. */
export default function PrePublishChecklist({ body, options }: { body: string; options?: PrePublishOptions }) {
  const warnings = prePublishWarnings(body, options);
  if (warnings.length === 0) return null;
  return (
    <div className="pre-publish" role="status">
      <div className="pre-publish-title">{t.prePublish.title}</div>
      <p className="muted small pre-publish-hint">{t.prePublish.hint}</p>
      <ul className="pre-publish-list">
        {warnings.map((w) => (
          <li key={w.code + label(w)} className="pre-publish-item">
            {label(w)}
          </li>
        ))}
      </ul>
    </div>
  );
}
