import { useEffect, useId, useRef, useState } from 'react';
import { ApiError, saveVoiceProfile, voiceWizardDraft, type VoiceProfile } from './api';
import { askConfirm } from './dialogs';
import { t } from './i18n';
import { sectionUrl } from './nav';
import {
  ANSWER_MAX,
  SAMPLE_MAX,
  WIZARD_KEYS,
  WIZARD_STEPS,
  emptyProgress,
  hasProgress,
  parseProgress,
  progressKey,
  type WizardProgress,
  type WizardReview,
} from './wizardProgress';

function errorText(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 429) return t.ai.tooMany;
    if (err.status === 403) return t.errors.forbidden;
    if (err.status === 422) return t.errors.invalid;
    if (err.detail.startsWith('ai_failed:')) {
      const code = err.detail.slice('ai_failed:'.length);
      return (t.ai.codes as Record<string, string>)[code] ?? t.ai.failed;
    }
  }
  return t.errors.generic;
}

function splitList(text: string): string[] {
  const out: string[] = [];
  const seen = new Set<string>();
  for (const part of text.split(/[,;\n]/)) {
    const s = part.trim();
    if (!s || seen.has(s.toLowerCase())) continue;
    seen.add(s.toLowerCase());
    out.push(s);
  }
  return out;
}

export function loadProgress(workspaceId: string): WizardProgress | null {
  try {
    return parseProgress(window.localStorage.getItem(progressKey(workspaceId)));
  } catch {
    return null;
  }
}

export function clearProgress(workspaceId: string): void {
  try {
    window.localStorage.removeItem(progressKey(workspaceId));
  } catch {
    /* storage blocked: nothing to clear */
  }
}

/**
 * Onboarding wizard for the voice profile (#84). Five steps, never forced: "Finish later" keeps the progress in
 * this browser and the profile screen offers to continue. Nothing reaches the profile until the last step.
 */
export default function VoiceWizard({
  workspaceId,
  profile,
  aiOn,
  onSaved,
  onClose,
}: {
  workspaceId: string;
  profile: VoiceProfile;
  aiOn: boolean;
  onSaved: (p: VoiceProfile) => void;
  onClose: () => void;
}) {
  const w = t.voiceWizard;
  const baseId = useId();
  const headingRef = useRef<HTMLHeadingElement>(null);
  const first = useRef(true);
  const [p, setP] = useState<WizardProgress>(() => loadProgress(workspaceId) ?? emptyProgress());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [foreign, setForeign] = useState<string[]>([]);

  useEffect(() => {
    try {
      window.localStorage.setItem(progressKey(workspaceId), JSON.stringify(p));
    } catch {
      /* storage full or blocked: the wizard still works, it just cannot resume */
    }
  }, [p, workspaceId]);

  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    headingRef.current?.focus();
  }, [p.step]);

  const go = (step: number) => {
    setError('');
    setP((cur) => ({ ...cur, step: Math.min(Math.max(step, 0), WIZARD_STEPS - 1) }));
  };

  async function createDraft() {
    setBusy(true);
    setError('');
    try {
      const d = await voiceWizardDraft(workspaceId, {
        answers: p.answers,
        samples: p.samples.filter((s) => s.trim()),
        use_ai: aiOn,
      });
      const review: WizardReview = {
        voice: d.voice,
        audience: d.audience,
        topics: d.topics.join(', '),
        neverSay: d.never_say.join(', '),
        storyBank: d.story_bank.join('\n'),
        source: d.source,
      };
      setForeign(d.warnings?.includes('foreign_script') ? (d.foreign_words ?? []) : []);
      setP((cur) => ({ ...cur, review }));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  async function save() {
    if (!p.review) return;
    if (!profile.is_empty && !(await askConfirm(w.replaceConfirm, { danger: true, confirmLabel: w.save }))) return;
    setBusy(true);
    setError('');
    try {
      const saved = await saveVoiceProfile(workspaceId, {
        voice: p.review.voice,
        audience: p.review.audience,
        topics: splitList(p.review.topics),
        never_say: splitList(p.review.neverSay),
        story_bank: p.review.storyBank
          .split(/\r?\n/)
          .map((s) => s.trim())
          .filter(Boolean),
        private_notes: profile.private_notes,
        share_what_worked: profile.share_what_worked,
      });
      clearProgress(workspaceId);
      onSaved(saved);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  async function startOver() {
    if (!(await askConfirm(w.startOverConfirm, { danger: true, confirmLabel: w.startOver }))) return;
    clearProgress(workspaceId);
    setForeign([]);
    setP(emptyProgress());
  }

  const patchReview = (change: Partial<WizardReview>) =>
    setP((cur) => (cur.review ? { ...cur, review: { ...cur.review, ...change } } : cur));

  const stepTitles = [w.steps.analytics, w.steps.questions, w.steps.texts, w.steps.review, w.steps.save];
  const id = (name: string) => `${baseId}-${name}`;

  return (
    <section className="voice-wizard card" aria-labelledby={id('title')}>
      <h3 id={id('title')} className="voice-wizard-title">
        {w.title}
      </h3>
      <ol className="voice-wizard-steps">
        {stepTitles.map((title, i) => (
          <li key={title} aria-current={i === p.step ? 'step' : undefined} className={i < p.step ? 'done' : ''}>
            <span className="visually-hidden">{w.stepOf(i + 1, WIZARD_STEPS)}: </span>
            {title}
          </li>
        ))}
      </ol>
      <h4 ref={headingRef} tabIndex={-1} className="voice-wizard-step-title">
        {w.stepOf(p.step + 1, WIZARD_STEPS)} · {stepTitles[p.step]}
      </h4>

      {p.step === 0 && (
        <div className="stack">
          <p>{w.analyticsText}</p>
          <p className="muted small">{w.analyticsOptional}</p>
          <a className="voice-wizard-link" href={sectionUrl('reports')}>
            {w.openReports}
          </a>
        </div>
      )}

      {p.step === 1 && (
        <div className="form wide">
          <p className="muted small">{w.questionsHint}</p>
          {WIZARD_KEYS.map((key) => (
            <label key={key} htmlFor={id(key)}>
              {w.questions[key]}
              <span className="muted small">{w.hints[key]}</span>
              <textarea
                id={id(key)}
                rows={2}
                dir="auto"
                maxLength={ANSWER_MAX}
                value={p.answers[key]}
                onChange={(e) => {
                  const value = e.target.value;
                  setP((cur) => ({ ...cur, answers: { ...cur.answers, [key]: value } }));
                }}
              />
            </label>
          ))}
        </div>
      )}

      {p.step === 2 && (
        <div className="form wide">
          <p className="muted small">{w.textsHint}</p>
          {p.samples.map((value, i) => (
            <label key={i} htmlFor={id(`sample-${i}`)}>
              {w.textLabel(i + 1)}
              <textarea
                id={id(`sample-${i}`)}
                rows={5}
                dir="auto"
                maxLength={SAMPLE_MAX}
                value={value}
                onChange={(e) => {
                  const next = e.target.value;
                  setP((cur) => ({ ...cur, samples: cur.samples.map((s, j) => (j === i ? next : s)) }));
                }}
              />
            </label>
          ))}
        </div>
      )}

      {p.step === 3 && (
        <div className="form wide">
          <p className="muted small">{aiOn ? w.reviewAiHint : w.reviewNoAiHint}</p>
          <div className="actions">
            <button type="button" className={p.review ? '' : 'primary'} disabled={busy} onClick={() => void createDraft()}>
              {busy ? t.ai.working : p.review ? w.createAgain : w.createDraft}
            </button>
          </div>
          {foreign.length > 0 && <p className="ai-warn small">{t.ai.foreignScript(foreign.join(', '))}</p>}
          {p.review && (
            <>
              <p className="muted small" role="status">
                {p.review.source === 'ai' ? w.fromAi : w.fromAnswers}
              </p>
              <label htmlFor={id('r-voice')}>
                {t.settings.voiceProfile.voice}
                <textarea
                  id={id('r-voice')}
                  rows={4}
                  dir="auto"
                  maxLength={10_000}
                  value={p.review.voice}
                  onChange={(e) => patchReview({ voice: e.target.value })}
                />
              </label>
              <label htmlFor={id('r-audience')}>
                {t.settings.voiceProfile.audience}
                <textarea
                  id={id('r-audience')}
                  rows={3}
                  dir="auto"
                  maxLength={10_000}
                  value={p.review.audience}
                  onChange={(e) => patchReview({ audience: e.target.value })}
                />
              </label>
              <label htmlFor={id('r-topics')}>
                {t.settings.voiceProfile.topics}
                <input
                  id={id('r-topics')}
                  type="text"
                  dir="auto"
                  maxLength={40 * 80}
                  value={p.review.topics}
                  onChange={(e) => patchReview({ topics: e.target.value })}
                />
              </label>
              <label htmlFor={id('r-never')}>
                {t.settings.voiceProfile.neverSay}
                <input
                  id={id('r-never')}
                  type="text"
                  dir="auto"
                  maxLength={100 * 64}
                  value={p.review.neverSay}
                  onChange={(e) => patchReview({ neverSay: e.target.value })}
                />
              </label>
              <label htmlFor={id('r-story')}>
                {t.settings.voiceProfile.storyBank}
                <span className="muted small">{t.settings.voiceProfile.storyBankHint}</span>
                <textarea
                  id={id('r-story')}
                  rows={3}
                  dir="auto"
                  maxLength={50 * 2_000}
                  value={p.review.storyBank}
                  onChange={(e) => patchReview({ storyBank: e.target.value })}
                />
              </label>
            </>
          )}
        </div>
      )}

      {p.step === 4 && (
        <div className="stack">
          <p>{p.review ? w.saveText : w.saveNeedsReview}</p>
          {!profile.is_empty && <p className="muted small">{w.saveReplaces}</p>}
          <p className="muted small">{w.privateKept}</p>
        </div>
      )}

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}

      <div className="actions voice-wizard-nav">
        {p.step > 0 && (
          <button type="button" disabled={busy} onClick={() => go(p.step - 1)}>
            {w.back}
          </button>
        )}
        {p.step < WIZARD_STEPS - 1 ? (
          <button type="button" className="primary" disabled={busy} onClick={() => go(p.step + 1)}>
            {p.step === 0 ? w.start : w.next}
          </button>
        ) : (
          <button type="button" className="primary" disabled={busy || !p.review} onClick={() => void save()}>
            {w.save}
          </button>
        )}
        <button type="button" className="link" disabled={busy} onClick={onClose}>
          {w.later}
        </button>
        {hasProgress(p) && (
          <button type="button" className="link" disabled={busy} onClick={() => void startOver()}>
            {w.startOver}
          </button>
        )}
      </div>
    </section>
  );
}
