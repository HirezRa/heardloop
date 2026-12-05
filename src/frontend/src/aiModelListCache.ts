/** Client cache + single 429 retry for POST /api/v1/ai/models (v0.17.4). */

export const MODELS_CACHE_TTL_MS = 30_000;

export type ModelsListBody = {
  provider: string;
  base_url: string;
  model: string;
  api_key?: string | null;
  keep_existing_key?: boolean;
};

export type ModelsListResult = {
  models: { id: string; label: string }[];
  normalized_url: string;
};

type CacheEntry = {
  at: number;
  fingerprint: string;
  result: ModelsListResult;
};

let cache: CacheEntry | null = null;

export function modelsListFingerprint(body: ModelsListBody): string {
  return JSON.stringify({
    provider: body.provider,
    base_url: body.base_url.trim(),
    keep_existing_key: Boolean(body.keep_existing_key),
    api_key: body.api_key ? 'set' : '',
  });
}

export function clearModelsListCache(): void {
  cache = null;
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function isTooManyRequests(err: unknown): boolean {
  return Boolean(err && typeof err === 'object' && (err as { status?: unknown }).status === 429);
}

function retryAfterSeconds(err: unknown): number {
  const raw =
    err && typeof err === 'object' ? (err as { retryAfter?: unknown }).retryAfter : undefined;
  return typeof raw === 'number' && Number.isFinite(raw) && raw > 0 ? raw : 1;
}

/** Call listFn; on 429 wait Retry-After (default 1s) and retry once. */
export async function listAiModelsWithRetry(
  body: ModelsListBody,
  listFn: (b: ModelsListBody) => Promise<ModelsListResult>,
  sleeper: (ms: number) => Promise<void> = sleep,
): Promise<ModelsListResult> {
  try {
    return await listFn(body);
  } catch (err) {
    if (!isTooManyRequests(err)) throw err;
    await sleeper(retryAfterSeconds(err) * 1000);
    return await listFn(body);
  }
}

/**
 * Reuse a successful list from the last 30s for the same endpoint fingerprint.
 * Pass force=true (refresh button) to bypass the cache.
 */
export async function listAiModelsCached(
  body: ModelsListBody,
  opts: {
    listFn: (b: ModelsListBody) => Promise<ModelsListResult>;
    force?: boolean;
    sleeper?: (ms: number) => Promise<void>;
    now?: () => number;
  },
): Promise<ModelsListResult> {
  const now = (opts.now ?? Date.now)();
  const fingerprint = modelsListFingerprint(body);
  if (
    !opts.force &&
    cache &&
    cache.fingerprint === fingerprint &&
    now - cache.at < MODELS_CACHE_TTL_MS
  ) {
    return cache.result;
  }
  const result = await listAiModelsWithRetry(body, opts.listFn, opts.sleeper);
  cache = { at: now, fingerprint, result };
  return result;
}
