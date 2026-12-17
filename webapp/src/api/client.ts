import { labels, t } from '../i18n';
import { getWebApp } from '../shell/telegram';

/** The texts of the failures every screen can meet, in the member's language (read when used). */
export const MESSAGES = labels<'expired' | 'notMember' | 'adminOnly' | 'rateLimited' | 'network' | 'server'>('err');

export type ErrorKind =
  | 'session_expired'
  | 'not_a_member'
  | 'permission_denied'
  | 'conflict'
  | 'refused'
  | 'validation'
  | 'not_found'
  | 'rate_limited'
  | 'network'
  | 'server';

export class ApiError extends Error {
  constructor(
    readonly kind: ErrorKind,
    message: string,
    readonly status: number,
    readonly body: unknown = null,
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

/** 409 conflict: `current` is the server's state, which the caller shows instead of its stale copy. */
export class ConflictError<T = unknown> extends ApiError {
  constructor(
    readonly reason: string,
    readonly current: T,
    body: unknown,
  ) {
    super('conflict', t('err.conflict'), 409, body);
    this.name = 'ConflictError';
  }
}

const MAX_WAIT_MS = 30_000;
/** A write that gets no answer in this time ends as a network error, so the write queue moves on. */
const WRITE_TIMEOUT_MS = 25_000;
const sleep = (ms: number): Promise<void> => new Promise((resolve) => setTimeout(resolve, ms));

function retryAfterMs(response: Response): number {
  const seconds = Number.parseInt(response.headers.get('Retry-After') ?? '', 10);
  return Math.min(Number.isFinite(seconds) && seconds > 0 ? seconds : 1, MAX_WAIT_MS / 1000) * 1000;
}

/** fetch with the credential in the header only; a 429 waits for Retry-After and retries once. */
async function send(path: string, init: RequestInit, attempt = 0): Promise<Response> {
  if (!path.startsWith('/api/')) throw new Error('API paths start with /api/');
  const initData = getWebApp()?.initData ?? ''; // read fresh on every request
  if (initData && path.includes(initData)) throw new Error('the credential never goes into a URL');
  const headers = new Headers(init.headers);
  // Outside Telegram there is no initData; the dev bypass (loopback, ENV=dev) admits that request.
  if (initData) headers.set('Authorization', 'tma ' + initData);
  let response: Response;
  const controller = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  // shortcut: only the wait for the reply is bounded for writes; a body that stalls after the headers is not.
  const stalled = new Promise<never>((_, reject) => {
    if ((init.method ?? 'GET') === 'GET') return;
    timer = setTimeout(() => {
      controller.abort();
      reject(new Error('timeout'));
    }, WRITE_TIMEOUT_MS);
  });
  try {
    const signal = init.signal ?? controller.signal;
    response = await Promise.race([fetch(path, { ...init, signal, headers, credentials: 'omit', cache: 'no-store' }), stalled]);
  } catch {
    throw new ApiError('network', MESSAGES.network, 0);
  } finally {
    clearTimeout(timer);
  }
  if (response.status === 429 && attempt === 0) {
    await sleep(retryAfterMs(response));
    return send(path, init, 1);
  }
  return response;
}

interface ErrorBody {
  error?: string;
  reason?: string;
  current?: unknown;
}

async function toError(response: Response): Promise<ApiError> {
  const body = (await response.json().catch(() => null)) as ErrorBody | null;
  const status = response.status;
  if (status === 401) return new ApiError('session_expired', MESSAGES.expired, status, body);
  if (status === 403) {
    return body?.error === 'permission_denied'
      ? new ApiError('permission_denied', MESSAGES.adminOnly, status, body)
      : new ApiError('not_a_member', MESSAGES.notMember, status, body);
  }
  if (status === 409) {
    return body?.error === 'conflict'
      ? new ConflictError(body.reason ?? '', body.current, body)
      : new ApiError('refused', body?.error ?? 'refused', status, body);
  }
  if (status === 422) return new ApiError('validation', t('err.validation'), status, body);
  if (status === 404) return new ApiError('not_found', t('err.notFound'), status, body);
  if (status === 429) return new ApiError('rate_limited', MESSAGES.rateLimited, status, body);
  return new ApiError('server', MESSAGES.server, status, body);
}

export interface ApiOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  body?: unknown;
  signal?: AbortSignal;
}

export async function api<T>(path: string, options: ApiOptions = {}): Promise<T> {
  const init: RequestInit = { method: options.method ?? 'GET' };
  if (options.signal) init.signal = options.signal;
  if (options.body !== undefined) {
    init.body = JSON.stringify(options.body);
    init.headers = { 'Content-Type': 'application/json' };
  }
  const response = await send(path, init);
  if (!response.ok) throw await toError(response);
  return (await response.json()) as T;
}

export type PhotoSize = 'thumbnail' | '1568';

/** Fetch an image with the header and return a blob: URL. The caller revokes it (see useImage). */
export async function loadImage(photoId: number, size: PhotoSize = 'thumbnail'): Promise<string> {
  const response = await send(`/api/photos/${photoId}/${size}`, {});
  if (!response.ok) throw await toError(response);
  return URL.createObjectURL(await response.blob());
}

export function describeError(error: unknown): string {
  return error instanceof ApiError ? error.message : MESSAGES.server;
}
