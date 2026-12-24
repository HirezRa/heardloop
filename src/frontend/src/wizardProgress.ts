// Onboarding wizard for the voice profile (#84): progress kept in this browser, and the one-time prompt rule.

export const WIZARD_KEYS = ['audience', 'goal', 'tone', 'topics', 'avoid', 'story'] as const;
export type WizardKey = (typeof WIZARD_KEYS)[number];
export const WIZARD_STEPS = 5; // analytics, questionnaire, own texts, review, save
export const SAMPLE_COUNT = 3;
export const ANSWER_MAX = 1000;
export const SAMPLE_MAX = 3000;

export interface WizardReview {
  voice: string;
  audience: string;
  topics: string;
  neverSay: string;
  storyBank: string;
  source: 'ai' | 'answers';
}

export interface WizardProgress {
  step: number;
  answers: Record<WizardKey, string>;
  samples: string[];
  review: WizardReview | null;
}

export function emptyProgress(): WizardProgress {
  return {
    step: 0,
    answers: { audience: '', goal: '', tone: '', topics: '', avoid: '', story: '' },
    samples: Array.from({ length: SAMPLE_COUNT }, () => ''),
    review: null,
  };
}

export const progressKey = (workspaceId: string) => `heardloop.voiceWizard.${workspaceId}`;

function str(v: unknown, max: number): string {
  return typeof v === 'string' ? v.slice(0, max) : '';
}

/** Saved progress, or null when there is none or it does not look like ours. */
export function parseProgress(raw: string | null): WizardProgress | null {
  if (!raw) return null;
  let data: unknown;
  try {
    data = JSON.parse(raw);
  } catch {
    return null;
  }
  if (!data || typeof data !== 'object') return null;
  const d = data as Record<string, unknown>;
  const out = emptyProgress();
  const step = Number(d.step);
  out.step = Number.isInteger(step) ? Math.min(Math.max(step, 0), WIZARD_STEPS - 1) : 0;
  const answers = (d.answers && typeof d.answers === 'object' ? d.answers : {}) as Record<string, unknown>;
  for (const key of WIZARD_KEYS) out.answers[key] = str(answers[key], ANSWER_MAX);
  if (Array.isArray(d.samples)) {
    out.samples = out.samples.map((_, i) => str((d.samples as unknown[])[i], SAMPLE_MAX));
  }
  const r = d.review as Record<string, unknown> | null | undefined;
  if (r && typeof r === 'object') {
    out.review = {
      voice: str(r.voice, 10_000),
      audience: str(r.audience, 10_000),
      topics: str(r.topics, 40 * 81),
      neverSay: str(r.neverSay, 100 * 65),
      storyBank: str(r.storyBank, 50 * 2001),
      source: r.source === 'ai' ? 'ai' : 'answers',
    };
  }
  return out;
}

export function hasProgress(p: WizardProgress | null): boolean {
  if (!p) return false;
  return (
    p.step > 0 ||
    p.review !== null ||
    WIZARD_KEYS.some((k) => p.answers[k].trim()) ||
    p.samples.some((s) => s.trim())
  );
}

/** Show the one-time prompt: editors and owners, an empty profile, not shown before in this workspace. */
export function shouldPromptWizard(opts: {
  role: string | undefined;
  workspaceId: string | undefined;
  profileEmpty: boolean;
  seen: string[] | undefined;
}): boolean {
  if (!opts.workspaceId || !opts.profileEmpty) return false;
  if (opts.role !== 'owner' && opts.role !== 'editor') return false;
  return !(opts.seen ?? []).includes(opts.workspaceId);
}

/** `seen` with this workspace added (kept short: the server accepts at most 50). */
export function markSeen(seen: string[] | undefined, workspaceId: string): string[] {
  const rest = (seen ?? []).filter((id) => id !== workspaceId);
  return [...rest, workspaceId].slice(-50);
}
