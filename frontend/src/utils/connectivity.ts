export const DEFAULT_CONNECTIVITY_CHECK_URL = 'https://clients3.google.com/generate_204';
export const DEFAULT_CONNECTIVITY_CHECK_INTERVAL_MS = 10_000;
export const DEFAULT_CONNECTIVITY_TIMEOUT_MS = 4_000;

/**
 * Returns true if a URL points to localhost, loopback, or a relative local path.
 * Localhost/local backend endpoints must never be treated as proof of internet connectivity.
 */
export function isLocalOrLoopbackUrl(rawUrl: string): boolean {
  const trimmed = rawUrl.trim();
  if (!trimmed || trimmed.startsWith('/')) {
    return true;
  }

  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    return true;
  }

  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
    return true;
  }

  const host = parsed.hostname.toLowerCase();
  if (
    host === 'localhost' ||
    host.endsWith('.localhost') ||
    host.endsWith('.local') ||
    host === '0.0.0.0' ||
    host === '::1' ||
    host === '[::1]' ||
    host.startsWith('127.')
  ) {
    return true;
  }

  return false;
}

export function resolveConnectivityCheckUrl(configured?: string): string {
  const raw = configured ?? import.meta.env.VITE_CONNECTIVITY_CHECK_URL;
  if (typeof raw === 'string' && raw.trim().length > 0 && !isLocalOrLoopbackUrl(raw)) {
    return raw.trim();
  }
  return DEFAULT_CONNECTIVITY_CHECK_URL;
}

export function resolveConnectivityIntervalMs(configured?: number): number {
  const raw =
    configured ??
    (import.meta.env.VITE_CONNECTIVITY_CHECK_INTERVAL_MS
      ? Number(import.meta.env.VITE_CONNECTIVITY_CHECK_INTERVAL_MS)
      : NaN);
  if (Number.isFinite(raw) && raw >= 500) {
    return raw;
  }
  return DEFAULT_CONNECTIVITY_CHECK_INTERVAL_MS;
}

export function resolveConnectivityTimeoutMs(configured?: number): number {
  const raw =
    configured ??
    (import.meta.env.VITE_CONNECTIVITY_TIMEOUT_MS
      ? Number(import.meta.env.VITE_CONNECTIVITY_TIMEOUT_MS)
      : NaN);
  if (Number.isFinite(raw) && raw >= 250) {
    return raw;
  }
  return DEFAULT_CONNECTIVITY_TIMEOUT_MS;
}

export async function fetchWithTimeout(
  url: string,
  init?: RequestInit & { timeoutMs?: number }
): Promise<Response> {
  const timeoutMs = init?.timeoutMs ?? DEFAULT_CONNECTIVITY_TIMEOUT_MS;
  const controller = new AbortController();
  const externalSignal = init?.signal;

  if (externalSignal?.aborted) {
    controller.abort();
  }

  const onExternalAbort = () => controller.abort();
  externalSignal?.addEventListener('abort', onExternalAbort, { once: true });

  const timer = setTimeout(() => {
    controller.abort();
  }, timeoutMs);

  try {
    const { timeoutMs: _ignored, signal: _origSignal, ...rest } = init ?? {};
    return await fetch(url, {
      ...rest,
      signal: controller.signal,
    });
  } finally {
    clearTimeout(timer);
    externalSignal?.removeEventListener('abort', onExternalAbort);
  }
}

/**
 * Probes an external HTTP endpoint to verify real internet reachability.
 * Uses `mode: 'no-cors'` so standard 204 endpoints (without CORS headers) resolve as opaque
 * responses when reachable and reject when Wi-Fi/internet is disconnected.
 */
export async function probeExternalInternet(options?: {
  url?: string;
  timeoutMs?: number;
  signal?: AbortSignal;
}): Promise<boolean> {
  if (options?.signal?.aborted) {
    return false;
  }

  const rawUrl = options?.url ?? resolveConnectivityCheckUrl();
  if (isLocalOrLoopbackUrl(rawUrl)) {
    return false;
  }

  try {
    const response = await fetchWithTimeout(rawUrl, {
      method: 'GET',
      mode: 'no-cors',
      cache: 'no-store',
      credentials: 'omit',
      timeoutMs: options?.timeoutMs ?? resolveConnectivityTimeoutMs(),
      signal: options?.signal,
    });

    if (response.type === 'opaque') {
      return true;
    }
    return response.ok || response.status === 204;
  } catch {
    return false;
  }
}

/**
 * Probes a local/backend JSON health endpoint (does NOT prove internet connectivity).
 */
export async function probeServiceHealth(
  url: string,
  options?: { timeoutMs?: number; signal?: AbortSignal }
): Promise<boolean> {
  if (options?.signal?.aborted) {
    return false;
  }
  try {
    const response = await fetchWithTimeout(url, {
      method: 'GET',
      cache: 'no-store',
      headers: { Accept: 'application/json' },
      timeoutMs: options?.timeoutMs ?? 3_000,
      signal: options?.signal,
    });
    return response.ok;
  } catch {
    return false;
  }
}
