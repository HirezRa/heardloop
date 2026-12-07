/** Pure helpers for the schedule time picker (#117). */

export const COMMON_TIMES = ['09:00', '12:00', '15:00', '18:00', '20:00'] as const;

const pad = (n: number) => String(n).padStart(2, '0');

export function parseHhMm(hhmm: string): { h: number; m: number } {
  const [h, m] = hhmm.split(':').map(Number);
  return { h: Number.isFinite(h) ? h : 9, m: Number.isFinite(m) ? m : 0 };
}

export function addMinutes(hhmm: string, delta: number): string {
  const { h, m } = parseHhMm(hhmm);
  const total = (((h * 60 + m + delta) % (24 * 60)) + 24 * 60) % (24 * 60);
  return `${pad(Math.floor(total / 60))}:${pad(total % 60)}`;
}

export function snapMinute(m: number): number {
  return Math.min(55, Math.round(m / 5) * 5);
}

export function formatHhMm(h: number, m: number): string {
  return `${pad(h)}:${pad(m)}`;
}
