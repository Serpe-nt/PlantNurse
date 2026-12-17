import { render } from 'preact';
import { act } from 'preact/test-utils';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { api, ApiError } from '../api';
import { scaleMax, num, axisNum } from '../charts/scale';
import { ADMIN, installServer } from '../editor/testing';
import { setLanguage, t } from '../i18n';
import { fakeWebApp, installWebApp } from '../shell/testing';
import { AdviceView } from './AdviceView';
import { type CareActions, useCareActions } from './actions';
import { meaningText } from './labels';
import { advice, button, click, flush, item, mount, unmountAll } from './testing';
import { resetWrites, write } from './writes';

beforeEach(() => {
  resetWrites();
  installWebApp(fakeWebApp());
});
afterEach(() => {
  setLanguage('en');
  unmountAll();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe('qa8 B48 snooze notice names the day the server chose', () => {
  it('uses the answer, not the stale card', async () => {
    installServer({
      'GET /api/me': { body: ADMIN },
      'POST /api/occurrences/101/snooze': {
        body: { plant_id: 21, care_state_revision: 5, items: [item({ snooze_to: '2026-12-18', state: 'snoozed' })] },
      },
    });
    let actions!: CareActions;
    function Harness(): null {
      actions = useCareActions(() => undefined);
      return null;
    }
    const host = document.createElement('div');
    await act(() => render(<Harness />, host));
    await act(async () => {
      await actions.snooze(item({ snooze_to: '2026-12-17' }));
    });
    const text = actions.notice?.kind === 'done' ? actions.notice.text : '';
    expect(text).toMatch(/18/);
    expect(text).not.toMatch(/17/);
    render(null, host);
  });
});

describe('qa8 B49 reservoir fine is never too wet', () => {
  it.each(['en', 'uk'] as const)('%s', (lang) => {
    setLanguage(lang);
    expect(meaningText('veto', 'reservoir')).not.toBe(meaningText('veto', 'bark_weight'));
    expect(meaningText('veto', 'reservoir')).toBe(t('meaning.veto_reservoir'));
    expect(meaningText('ready', 'reservoir')).toBe(meaningText('ready', null));
  });
  it('en text', () => expect(meaningText('veto', 'reservoir')).not.toContain('too wet'));
});

describe('qa8 A108 refused claim reloads the screen', () => {
  it('calls changed after a 409 already_claimed and keeps the error text', async () => {
    const changed = vi.fn();
    globalThis.fetch = vi.fn(async () =>
      new Response(JSON.stringify({ error: 'already_claimed', detail: null }), { status: 409, headers: { 'Content-Type': 'application/json' } }),
    ) as unknown as typeof fetch;
    function Probe() {
      const a = useCareActions(changed);
      return (
        <div>
          <button type="button" onClick={() => void a.claim(item({ can_claim: true }))}>Claim</button>
          <p class="err">{a.error ?? ''}</p>
        </div>
      );
    }
    const host = await mount(<Probe />);
    await click(button(host, 'Claim'));
    await flush();
    expect(host.querySelector('.err')?.textContent).not.toBe('');
    expect(changed).toHaveBeenCalledTimes(1);
  });
});

describe('qa8 B50 refill hold wording', () => {
  const hold = { kind: 'water' as const, reason: 'Check before any refill: no check yet.', evidence: [] };
  const textOf = async (refill: boolean): Promise<string> => {
    const host = document.createElement('div');
    await act(() => render(<AdviceView advice={advice({ holds: [hold] })} refill={refill} />, host));
    const text = host.textContent ?? '';
    render(null, host);
    return text;
  };
  it('names the refill for a reservoir plant, the watering otherwise', async () => {
    expect(await textOf(true)).toContain('Hold on refilling: Check');
    expect(await textOf(true)).not.toContain('Hold on watering');
    expect(await textOf(false)).toContain('Hold on watering');
  });
  it('a reservoir check advice is a refill hold without the prop', async () => {
    const host = document.createElement('div');
    await act(() => render(<AdviceView advice={advice({ holds: [hold], check_kind: 'reservoir' })} />, host));
    expect(host.textContent).toContain('Hold on refilling');
    render(null, host);
  });
});

describe('qa8 A109 a stalled write frees the queue', () => {
  it('times out as a network error and lets the next write start', async () => {
    vi.useFakeTimers();
    const fetchMock = vi.fn(() => new Promise<Response>(() => undefined));
    vi.stubGlobal('fetch', fetchMock);
    const first = write('k1', () => api('/api/plants/1/care', { method: 'POST', body: {} }));
    const firstFailure = first.catch((e: unknown) => e);
    void write('k2', () => api('/api/plants/2/care', { method: 'POST', body: {} })).catch(() => undefined);
    await vi.advanceTimersByTimeAsync(24_000);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(2_000);
    const failure = await firstFailure;
    expect(failure).toBeInstanceOf(ApiError);
    expect((failure as ApiError).kind).toBe('network');
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});

describe('qa8 A110 axis top label is the scale top', () => {
  it.each([[0.03], [0.2], [0.042], [3], [0.002]])('%s', (v) => {
    const max = scaleMax([v]);
    expect(Number(axisNum(max))).toBeCloseTo(max, 6);
  });
  it('bar label keeps a dim value', () => {
    expect(num(0.03)).toBe('0.03');
    expect(num(2.54)).toBe('2.5');
  });
});
