import { useId, useState } from 'react';
import { ApiError, addStoryBankItem, draftFromIdea, draftQuestions, type DraftAnswer } from './api';
import { answersToSend, storyItem, type DraftQuestion as Question } from './draftIdea';
import { t } from './i18n';
import { sectionUrl } from './nav';

export interface IdeaDraft {
  text: string;
  warnings: string[];
  foreignWords: string[];
}

function errorText(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 429) return t.ai.tooMany;
    if (err.detail === 'ai_not_configured') return t.ai.notConfigured;
    if (err.detail === 'story_bank_full') return t.draftIdea.storyBankFull;
    if (err.detail.startsWith('ai_failed:')) {
      const code = err.detail.slice('ai_failed:'.length);
      return (t.ai.codes as Record<string, string>)[code] ?? t.ai.failed;
    }
  }
  return t.errors.generic;
}

/**
 * Ask before write (#83): the AI first asks 2-3 short questions about facts the idea is missing. The writer
 * answers, skips a question or writes anyway; answers can go to the story bank with one click. Without AI the
 * button explains how to connect it.
 */
export default function DraftFromIdea({
  workspaceId,
  idea,
  aiOn,
  isOwner,
  disabled,
  useLabel,
  onUse,
}: {
  workspaceId: string;
  idea: string;
  aiOn: boolean;
  isOwner: boolean;
  disabled?: boolean;
  /** Label of the button that takes the finished draft (e.g. "Create draft" or "Replace post text"). */
  useLabel: string;
  /** Returns an error message to keep the draft open, or nothing when it was taken. */
  onUse: (draft: IdeaDraft) => Promise<string | void> | string | void;
}) {
  const formId = useId();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState<'asking' | 'writing' | 'using' | null>(null);
  const [questions, setQuestions] = useState<Question[] | null>(null);
  const [draft, setDraft] = useState<IdeaDraft | null>(null);
  const [error, setError] = useState('');
  const [note, setNote] = useState('');

  function reset() {
    setOpen(false);
    setQuestions(null);
    setDraft(null);
    setError('');
    setNote('');
  }

  async function start() {
    setOpen(true);
    setDraft(null);
    setError('');
    setNote('');
    if (!aiOn) return;
    if (!idea.trim()) {
      setError(t.ai.nothingToWorkOn);
      return;
    }
    setBusy('asking');
    try {
      const res = await draftQuestions(workspaceId, idea);
      const qs = res.questions.map((question) => ({ question, answer: '', skipped: false, saved: false }));
      if (qs.length === 0) {
        setQuestions([]);
        await write([]);
        return;
      }
      setQuestions(qs);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy((b) => (b === 'asking' ? null : b));
    }
  }

  async function write(answers: DraftAnswer[]) {
    setBusy('writing');
    setError('');
    try {
      const res = await draftFromIdea(workspaceId, idea, answers);
      if (!res.text) {
        setError(t.ai.codes.empty);
        return;
      }
      setDraft({ text: res.text, warnings: res.warnings ?? [], foreignWords: res.foreign_words ?? [] });
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(null);
    }
  }

  function patch(i: number, change: Partial<Question>) {
    setQuestions((qs) => (qs ? qs.map((q, j) => (j === i ? { ...q, ...change } : q)) : qs));
  }

  async function saveToBank(i: number) {
    const q = questions?.[i];
    if (!q || !q.answer.trim()) return;
    setError('');
    try {
      await addStoryBankItem(workspaceId, storyItem(q));
      patch(i, { saved: true });
      setNote(t.draftIdea.savedToBank);
    } catch (err) {
      setError(errorText(err));
    }
  }

  async function use() {
    if (!draft) return;
    setBusy('using');
    try {
      const problem = await onUse(draft);
      if (problem) setError(problem);
      else reset();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(null);
    }
  }

  const locked = disabled || busy !== null;

  if (!open) {
    return (
      <button type="button" className="draft-idea-btn" disabled={disabled} onClick={() => void start()}>
        {t.draftIdea.button}
      </button>
    );
  }

  return (
    <div className="draft-idea" role="group" aria-labelledby={`${formId}-title`}>
      <h3 id={`${formId}-title`} className="draft-idea-title">
        {t.draftIdea.title}
      </h3>
      {!aiOn ? (
        <div className="draft-idea-noai">
          <p className="muted small">{isOwner ? t.draftIdea.noAiOwner : t.draftIdea.noAiMember}</p>
          {isOwner && (
            <a className="draft-idea-link" href={sectionUrl('settings', { tab: 'ai' })}>
              {t.draftIdea.openAiSettings}
            </a>
          )}
          <div className="actions">
            <button type="button" onClick={reset}>
              {t.posts.close}
            </button>
          </div>
        </div>
      ) : (
        <>
          {busy === 'asking' && (
            <p className="muted small" role="status">
              {t.draftIdea.asking}
            </p>
          )}
          {questions && questions.length > 0 && !draft && (
            <form
              className="draft-idea-form"
              onSubmit={(e) => {
                e.preventDefault();
                void write(answersToSend(questions));
              }}
            >
              <p className="muted small">{t.draftIdea.questionsHint}</p>
              {questions.map((q, i) => {
                const fieldId = `${formId}-q${i}`;
                return (
                  <div key={fieldId} className="draft-idea-question">
                    <label htmlFor={fieldId}>
                      <bdi dir="auto">{q.question}</bdi>
                    </label>
                    {q.skipped ? (
                      <p className="muted small">
                        {t.draftIdea.skipped}{' '}
                        <button type="button" className="link" onClick={() => patch(i, { skipped: false })}>
                          {t.draftIdea.undoSkip}
                        </button>
                      </p>
                    ) : (
                      <>
                        <textarea
                          id={fieldId}
                          dir="auto"
                          rows={2}
                          maxLength={2000}
                          value={q.answer}
                          disabled={locked}
                          onChange={(e) => patch(i, { answer: e.target.value, saved: false })}
                        />
                        <div className="actions draft-idea-q-actions">
                          <button type="button" disabled={locked} onClick={() => patch(i, { skipped: true })}>
                            {t.draftIdea.skip}
                          </button>
                          <button
                            type="button"
                            disabled={locked || !q.answer.trim() || q.saved}
                            onClick={() => void saveToBank(i)}
                          >
                            {q.saved ? t.draftIdea.inBank : t.draftIdea.saveToBank}
                          </button>
                        </div>
                      </>
                    )}
                  </div>
                );
              })}
              <div className="actions">
                <button type="submit" className="primary" disabled={locked}>
                  {busy === 'writing' ? t.ai.working : t.draftIdea.write}
                </button>
                <button type="button" disabled={locked} onClick={() => void write([])}>
                  {t.draftIdea.writeAnyway}
                </button>
                <button type="button" className="link" disabled={busy === 'writing'} onClick={reset}>
                  {t.posts.close}
                </button>
              </div>
            </form>
          )}
          {questions && questions.length === 0 && busy === 'writing' && (
            <p className="muted small" role="status">
              {t.ai.working}
            </p>
          )}
          {draft && (
            <div className="ai-result" role="status">
              {draft.warnings.includes('foreign_script') && draft.foreignWords.length > 0 && (
                <p className="ai-warn small">{t.ai.foreignScript(draft.foreignWords.join(', '))}</p>
              )}
              <div className="ai-text" dir="auto">
                {draft.text}
              </div>
              <div className="actions">
                <button type="button" className="primary" disabled={locked} onClick={() => void use()}>
                  {useLabel}
                </button>
                <button type="button" className="link" disabled={locked} onClick={reset}>
                  {t.ai.discard}
                </button>
              </div>
            </div>
          )}
          {!busy && !draft && error && !questions?.length && (
            <div className="actions">
              <button type="button" onClick={reset}>
                {t.posts.close}
              </button>
            </div>
          )}
        </>
      )}
      {note && (
        <p className="ok small" role="status">
          {note}
        </p>
      )}
      {error && (
        <p className="error small" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
