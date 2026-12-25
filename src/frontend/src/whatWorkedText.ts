/** "What worked" helpers (#90). No React or i18n so Node strip-types tests can import them. */

/** "09:00" and "11:59" for the block that starts at hour 9 and spans `block` hours. */
export function hourRange(key: string, block: number): [string, string] | null {
  const start = Number(key);
  if (!Number.isInteger(start) || start < 0 || start > 23 || block < 1) return null;
  const end = Math.min(23, start + block - 1);
  const pad = (n: number) => String(n).padStart(2, '0');
  return [`${pad(start)}:00`, `${pad(end)}:59`];
}
