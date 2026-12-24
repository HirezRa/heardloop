// Ask before write (#83): pure helpers for the question form.

export interface DraftQuestion {
  question: string;
  answer: string;
  skipped: boolean;
  saved: boolean;
}

export const STORY_ITEM_MAX = 2000;

/** One story-bank line from a question and its answer. */
export function storyItem(q: Pick<DraftQuestion, 'question' | 'answer'>): string {
  return `${q.question.trim()}\n${q.answer.trim()}`.slice(0, STORY_ITEM_MAX);
}

/** Answers that go to the model: skipped and empty ones are left out. */
export function answersToSend(questions: DraftQuestion[]): { question: string; answer: string }[] {
  return questions
    .filter((q) => !q.skipped && q.answer.trim())
    .map((q) => ({ question: q.question, answer: q.answer.trim() }));
}
