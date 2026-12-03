import { act } from 'preact/test-utils';
import { render } from 'preact';
import { useImage } from './hooks';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fakeWebApp, installWebApp, jsonResponse } from '../shell/testing';
import { api, ApiError, ConflictError, loadImage, MESSAGES } from './client';

const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  vi.stubGlobal('fetch', fetchMock);
  installWebApp(fakeWebApp());
});
afterEach(() => {
  fetchMock.mockReset();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

function lastCall(): { url: string; headers: Headers; init: RequestInit } {
  const [url, init] = fetchMock.mock.calls.at(-1) as [string, RequestInit];
  return { url, headers: new Headers(init.headers), init };
}

describe('credential', () => {
  it('sends initData in the Authorization header only', async () => {
    fetchMock.mockResolvedValue(jsonResponse(200, { ok: true }));
    const tg = fakeWebApp();
    installWebApp(tg);
    await api('/api/me');
    const { url, headers, init } = lastCall();
    expect(headers.get('Authorization')).toBe('tma ' + tg.initData);
    expect(url).toBe('/api/me');
    expect(url).not.toContain(tg.initData);
    expect(url).not.toContain('hash=');
    expect(init.credentials).toBe('omit');
    expect(JSON.stringify(init.body ?? '')).not.toContain(tg.initData);
  });

  it('reads initData fresh on every request', async () => {
    fetchMock.mockImplementation(() => Promise.resolve(jsonResponse(200, {})));
    await api('/api/me');
    installWebApp(fakeWebApp({ initData: 'auth_date=2&hash=def' }));
    await api('/api/me');
    expect(lastCall().headers.get('Authorization')).toBe('tma auth_date=2&hash=def');
  });

  it('refuses a path that carries the credential', async () => {
    const tg = fakeWebApp();
    installWebApp(tg);
    await expect(api('/api/me?x=' + tg.initData)).rejects.toThrow(/never goes into a URL/);
    await expect(api('https://elsewhere.example/api/me')).rejects.toThrow(/start with \/api\//);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('sends no header outside Telegram (the dev bypass decides)', async () => {
    installWebApp(undefined);
    fetchMock.mockResolvedValue(jsonResponse(200, {}));
    await api('/api/me');
    expect(lastCall().headers.has('Authorization')).toBe(false);
  });

  it('sends a JSON body with the method', async () => {
    fetchMock.mockResolvedValue(jsonResponse(200, {}));
    await api('/api/x', { method: 'PUT', body: { a: 1 } });
    const { init, headers } = lastCall();
    expect(init.method).toBe('PUT');
    expect(init.body).toBe('{"a":1}');
    expect(headers.get('Content-Type')).toBe('application/json');
  });
});

describe('errors', () => {
  it('401 says the session expired', async () => {
    fetchMock.mockResolvedValue(jsonResponse(401, { error: 'unauthenticated', reason: 'expired' }));
    const error = await api('/api/me').catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).kind).toBe('session_expired');
    expect((error as ApiError).message).toBe(
      'This session has expired. Close the app and open it again from the chat.',
    );
  });

  it('a 401 leaves the caller state alone and the next call still works', async () => {
    const draft = { width: 3.2 };
    fetchMock.mockResolvedValueOnce(jsonResponse(401, { error: 'unauthenticated', reason: 'expired' }));
    await expect(api('/api/rooms/1', { method: 'PUT', body: draft })).rejects.toBeInstanceOf(ApiError);
    expect(draft).toEqual({ width: 3.2 });
    fetchMock.mockResolvedValueOnce(jsonResponse(200, { saved: true }));
    await expect(api('/api/rooms/1', { method: 'PUT', body: draft })).resolves.toEqual({ saved: true });
  });

  it('403 not_a_member and permission_denied have their own messages', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(403, { error: 'not_a_member' }));
    expect(await api('/api/me').catch((e: ApiError) => e.message)).toBe(MESSAGES.notMember);
    expect(MESSAGES.notMember).toBe('You are no longer a member of this household.');
    fetchMock.mockResolvedValueOnce(jsonResponse(403, { error: 'permission_denied', operation: 'save_room' }));
    const denied = (await api('/api/me').catch((e: unknown) => e)) as ApiError;
    expect(denied.kind).toBe('permission_denied');
    expect(denied.message).toBe('Only the admin can change this.');
  });

  it('409 conflict hands the current state to the caller', async () => {
    const current = { room_id: 4, revision: 9 };
    fetchMock.mockResolvedValue(jsonResponse(409, { error: 'conflict', reason: 'stale_revision', current }));
    const error = (await api('/api/rooms/4', { method: 'PUT', body: {} }).catch((e: unknown) => e)) as ConflictError<typeof current>;
    expect(error).toBeInstanceOf(ConflictError);
    expect(error.current).toEqual(current);
    expect(error.reason).toBe('stale_revision');
  });

  it('409 with another code is a refusal carrying the code', async () => {
    fetchMock.mockResolvedValue(jsonResponse(409, { error: 'undo_expired', detail: null }));
    const error = (await api('/api/x').catch((e: unknown) => e)) as ApiError;
    expect(error.kind).toBe('refused');
    expect(error.message).toBe('undo_expired');
  });

  it('429 waits for Retry-After and retries once', async () => {
    vi.useFakeTimers();
    fetchMock
      .mockResolvedValueOnce(jsonResponse(429, { error: 'rate_limited', retry_after_s: 3 }, { 'Retry-After': '3' }))
      .mockResolvedValueOnce(jsonResponse(200, { ok: 1 }));
    const pending = api('/api/me');
    await vi.advanceTimersByTimeAsync(2900);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(200);
    await expect(pending).resolves.toEqual({ ok: 1 });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it('a second 429 is an error, not another retry', async () => {
    vi.useFakeTimers();
    fetchMock.mockImplementation(() =>
      Promise.resolve(jsonResponse(429, { error: 'rate_limited' }, { 'Retry-After': '1' })),
    );
    const pending = api('/api/me').catch((e: unknown) => e);
    await vi.advanceTimersByTimeAsync(5000);
    expect(((await pending) as ApiError).kind).toBe('rate_limited');
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it('a network failure is a network error', async () => {
    fetchMock.mockRejectedValue(new TypeError('failed'));
    expect(((await api('/api/me').catch((e: unknown) => e)) as ApiError).kind).toBe('network');
  });
});

describe('images', () => {
  let created: string[];
  let revoked: string[];
  beforeEach(() => {
    created = [];
    revoked = [];
    let n = 0;
    URL.createObjectURL = vi.fn(() => {
      const url = 'blob:http://app.test/' + ++n;
      created.push(url);
      return url;
    });
    URL.revokeObjectURL = vi.fn((url: string) => void revoked.push(url));
  });

  it('loadImage fetches with the header and returns a blob: URL', async () => {
    fetchMock.mockResolvedValue(new Response(new Blob(['png'], { type: 'image/png' })));
    const url = await loadImage(7, '1568');
    expect(url.startsWith('blob:')).toBe(true);
    const call = lastCall();
    expect(call.url).toBe('/api/photos/7/1568');
    expect(call.headers.get('Authorization')).toMatch(/^tma /);
  });

  it('useImage revokes the URL when the image leaves the screen', async () => {
    fetchMock.mockResolvedValue(new Response(new Blob(['png'], { type: 'image/png' })));
    const seen: (string | null)[] = [];
    const Probe = () => {
      seen.push(useImage(7).url);
      return null;
    };
    const host = document.createElement('div');
    await act(() => render(<Probe />, host));
    await act(() => new Promise((resolve) => setTimeout(resolve, 0)));
    expect(seen.at(-1)).toBe(created[0]);
    expect(revoked).toEqual([]);
    await act(() => render(null, host));
    expect(revoked).toEqual(created);
  });

  it('an image that arrives after the screen is gone is revoked at once', async () => {
    let resolve: (r: Response) => void = () => undefined;
    fetchMock.mockReturnValue(new Promise<Response>((r) => (resolve = r)));
    const Probe = () => {
      useImage(8);
      return null;
    };
    const host = document.createElement('div');
    await act(() => render(<Probe />, host));
    await act(() => render(null, host));
    await act(async () => {
      resolve(new Response(new Blob(['x'])));
      await new Promise((r) => setTimeout(r, 0));
    });
    expect(revoked).toEqual(created);
    expect(created).toHaveLength(1);
  });
});
