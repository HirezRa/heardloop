/** Helpers for the paged post list. Pure, so Node strip-types tests can import them. */

import type { PostStatus } from './api';

export type StatusCounts = Partial<Record<PostStatus, number>>;

/** Appends a page, skipping posts already shown (a post updated meanwhile can move between pages). */
export function appendPage<T extends { id: string }>(shown: T[], page: T[]): T[] {
  const seen = new Set(shown.map((p) => p.id));
  return [...shown, ...page.filter((p) => !seen.has(p.id))];
}

/** Search text as the API takes it: trimmed, without control characters. */
export function searchTerm(raw: string): string {
  return raw.replace(/[\u0000-\u001f\u007f-\u009f]/g, ' ').trim();
}

export function tabCountsOf(counts: StatusCounts): { posts: number; ideas: number } {
  let posts = 0;
  for (const [status, n] of Object.entries(counts)) if (status !== 'idea') posts += n ?? 0;
  return { posts, ideas: counts.idea ?? 0 };
}

/** Totals for the "in progress" and "published" groups of the posts list. */
export function groupTotals(counts: StatusCounts, status: PostStatus | ''): { working: number; published: number } {
  const published = counts.published ?? 0;
  if (status === 'published') return { working: 0, published };
  if (status) return { working: counts[status] ?? 0, published: 0 };
  return { working: tabCountsOf(counts).posts - published, published };
}
