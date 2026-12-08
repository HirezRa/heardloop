/**
 * Idea backlog helpers (prompt 56). Pure logic for tests and the Posts / Ideas UI.
 */

import type { Post, PostStatus } from './api';

export type PostsView = 'editor' | 'list' | 'ideas';

/** Counts for the Posts / Ideas tabs. Posts exclude ideas. */
export function postTabCounts(items: { status: PostStatus }[]): { posts: number; ideas: number } {
  let posts = 0;
  let ideas = 0;
  for (const p of items) {
    if (p.status === 'idea') ideas += 1;
    else posts += 1;
  }
  return { posts, ideas };
}

export function ideaItems(items: Post[]): Post[] {
  return items
    .filter((p) => p.status === 'idea')
    .slice()
    .sort((a, b) => (a.created_at < b.created_at ? 1 : a.created_at > b.created_at ? -1 : 0));
}

export function nonIdeaItems(items: Post[]): Post[] {
  return items.filter((p) => p.status !== 'idea');
}

/** Body for POST /posts when capturing an idea (no account/media/link). */
export function createIdeaPayload(input: {
  body: string;
  idea_topic?: string;
  idea_format?: string;
}): {
  body: string;
  as_idea: true;
  media_ids: [];
  idea_topic: string | null;
  idea_format: string | null;
} {
  const topic = (input.idea_topic ?? '').trim();
  const format = (input.idea_format ?? '').trim();
  return {
    body: input.body,
    as_idea: true,
    media_ids: [],
    idea_topic: topic || null,
    idea_format: format || null,
  };
}

/** Unique non-empty topic/format values from existing ideas (for suggestions). */
export function ideaSuggestions(
  items: { idea_topic: string | null; idea_format: string | null }[],
): { topics: string[]; formats: string[] } {
  const topics = new Set<string>();
  const formats = new Set<string>();
  for (const p of items) {
    if (p.idea_topic?.trim()) topics.add(p.idea_topic.trim());
    if (p.idea_format?.trim()) formats.add(p.idea_format.trim());
  }
  return {
    topics: [...topics].sort((a, b) => a.localeCompare(b)),
    formats: [...formats].sort((a, b) => a.localeCompare(b)),
  };
}

/**
 * Dirty check for a new or open idea. Opening "new idea" alone is not dirty
 * (unlike the old as_idea flag that always marked dirty).
 */
export function isIdeaDirty(
  selected: { body: string; idea_topic: string | null; idea_format: string | null } | null,
  draft: { body: string; idea_topic: string; idea_format: string },
): boolean {
  if (!selected) {
    return !!draft.body.trim() || !!draft.idea_topic.trim() || !!draft.idea_format.trim();
  }
  return (
    draft.body !== selected.body ||
    draft.idea_topic !== (selected.idea_topic ?? '') ||
    draft.idea_format !== (selected.idea_format ?? '')
  );
}

export function filterIdeas(
  ideas: Post[],
  search: string,
  topic: string,
  format: string,
): Post[] {
  const q = search.trim().toLowerCase();
  return ideas.filter((p) => {
    if (topic && (p.idea_topic ?? '') !== topic) return false;
    if (format && (p.idea_format ?? '') !== format) return false;
    if (!q) return true;
    return (
      p.body.toLowerCase().includes(q) ||
      (p.idea_topic ?? '').toLowerCase().includes(q) ||
      (p.idea_format ?? '').toLowerCase().includes(q)
    );
  });
}

/** Filter chrome only when the list is long enough that search helps. */
export const IDEA_FILTER_MIN = 6;

export function showIdeaFilterRow(ideaCount: number): boolean {
  return ideaCount >= IDEA_FILTER_MIN;
}

export function ideaFiltersActive(search: string, topic: string, format: string): boolean {
  return !!(search.trim() || topic || format);
}

/** Accessible name: "Promote to draft: first forty chars…" */
export function ideaActionAria(actionLabel: string, body: string, max = 40): string {
  const text = body.trim().replace(/\s+/g, ' ');
  const snippet = text.length <= max ? text : `${text.slice(0, max).trimEnd()}…`;
  return snippet ? `${actionLabel}: ${snippet}` : actionLabel;
}

/** Empty capture: keep the button enabled; caller focuses the field and shows this. */
export function ideaCaptureError(body: string, requiredMessage: string): string | null {
  return body.trim() ? null : requiredMessage;
}
