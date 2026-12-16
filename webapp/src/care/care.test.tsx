import { render } from 'preact';
import { act } from 'preact/test-utils';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '../api';
import { ADMIN, installServer } from '../editor/testing';
import { fakeWebApp, installWebApp } from '../shell/testing';
import { useCareActions, type CareActions } from './actions';
import { AdviceView } from './AdviceView';
import { careError } from './hooks';
import { CareNotice } from './CareNotice';
import { OccurrenceCard } from './OccurrenceCard';
import { advice, done, item, mount, unmountAll, watered } from './testing';
import type { OccurrenceItem, ResponseOption, TaskKind } from './types';
import { resetWrites } from './writes';

const stub = (over: Partial<CareActions> = {}): CareActions => ({
  notice: null, busy: false, error: null, dismiss: vi.fn(), complete: vi.fn(), override: vi.fn(), waterToo: vi.fn(), claim: vi.fn(),
  release: vi.fn(), snooze: vi.fn(), care: vi.fn(), reading: vi.fn(), growth: vi.fn(), acknowledge: vi.fn(), undo: vi.fn(), ...over,
});
const opt = (response: ResponseOption['response'], label: string, extra: Partial<ResponseOption> = {}): ResponseOption => ({ response, label, check_kind: null, level: null, observation: null, ...extra });
const buttons = (host: HTMLElement): string[] => [...host.querySelectorAll('button')].map((b) => b.textContent ?? '');

beforeEach(() => {
  resetWrites();
  installWebApp(fakeWebApp());
});
afterEach(() => {
  vi.useRealTimers();
  unmountAll();
  vi.unstubAllGlobals();
});

// web-api.md 11.2: what each kind offers, as the server composes it.
const reading = (label: string, level: string): ResponseOption => opt('reading', label, { check_kind: 'top_2cm', level });
const observed = ['Same', 'Better', 'Worse', 'New growth', 'Symptom gone'].map((label) => opt('observed', label, { observation: label.toLowerCase().replace(' ', '_') }));
const OFFERS: [TaskKind, ResponseOption[], boolean, boolean][] = [
  // kind, the server's responses, can_claim, snooze offered
  ['water', [watered, reading('Not yet: still moist', 'still_moist'), reading('Not yet: wet', 'wet')], true, true],
  ['refill', [watered, reading('Not yet: low', 'low')], true, true],
  ['check', [reading('Dry', 'dry'), reading('Still moist', 'still_moist'), reading('Wet', 'wet')], false, false],
  ['reservoir_check', [reading('Empty', 'empty'), reading('Low', 'low'), reading('Fine', 'fine')], false, false],
  ['rotate', [done], false, true],
  ['feed', [done], false, true],
  ['risk_fix', [done, opt('not_now', 'Not now')], false, true],
  ['pest_check', [opt('nothing_found', 'Nothing found'), opt('found_something', 'Found something')], false, true],
  ['follow_up', observed, false, false],
  ['rescue_checkpoint', observed, false, false],
  ['photo_request', [opt('not_now', 'Not now')], false, false],
  ['intake_question', [opt('not_now', 'Not now')], false, false],
];

describe('a task card offers exactly what the server lists', () => {
  it.each(OFFERS)('%s: its responses, a claim only for watering, a snooze only when snooze_to is set', async (kind, responses, claim, snooze) => {
    const task = item({ kind, responses, can_claim: claim, snooze_to: snooze ? '2026-12-02' : null });
    const host = await mount(<OccurrenceCard item={task} actions={stub()} />);
    const expected = [...responses.map((r) => r.label), ...(claim ? ["I'll water this".replace('water', kind === 'refill' ? 'refill' : 'water')] : []), ...(snooze ? ['Snooze to Wed, Dec 2'] : [])];
    expect(buttons(host)).toEqual(expected);
  });

  it('shows the hint for a photo request and for an intake question, and no other task', async () => {
    const photo = item({ kind: 'photo_request', responses: [opt('not_now', 'Not now')], hint: 'send_in_chat', can_claim: false, snooze_to: null });
    expect((await mount(<OccurrenceCard item={photo} actions={stub()} />)).textContent).toContain('Send it in the chat.');
    unmountAll();
    const intake = item({ kind: 'intake_question', responses: [opt('not_now', 'Not now')], hint: 'answer_in_chat', can_claim: false, snooze_to: null });
    expect((await mount(<OccurrenceCard item={intake} actions={stub()} />)).textContent).toContain('Answer it in the chat.');
    unmountAll();
    expect((await mount(<OccurrenceCard item={item()} actions={stub()} />)).textContent).not.toContain('in the chat');
  });

  it('shows the release button only when the server says the actor holds the claim', async () => {
    const mine: OccurrenceItem = item({ can_claim: false, can_release_claim: true, claim: { claimant: { member_id: 7, display_name: 'Ada' }, state: 'active', expires_at: '2026-12-01T12:00:00Z' } });
    const actions = stub();
    const host = await mount(<OccurrenceCard item={mine} actions={actions} />);
    expect(host.textContent).toContain('Ada is on it');
    expect(buttons(host)).toContain('Not me after all');
    expect(buttons(host)).not.toContain("I'll water this");
    const release = [...host.querySelectorAll('button')].find((b) => b.textContent === 'Not me after all') as HTMLButtonElement;
    release.click();
    expect(actions.release).toHaveBeenCalledWith(mine);
    unmountAll();
    const theirs = item({ can_claim: false, can_release_claim: false, claim: { claimant: { member_id: 9, display_name: 'Anna' }, state: 'active', expires_at: '2026-12-01T12:00:00Z' } });
    expect(buttons(await mount(<OccurrenceCard item={theirs} actions={stub()} />))).not.toContain('Not me after all');
  });
});

describe('Undo', () => {
  it('is hidden once its undo_until has passed', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'] });
    const record = { kind: 'care' as const, id: 9, recorded_at: new Date().toISOString(), undo_until: new Date(Date.now() + 8_000).toISOString() };
    const host = document.createElement('div');
    await act(() => render(<CareNotice actions={stub({ notice: { kind: 'done', text: 'Recorded.', record, hint: null } })} />, host));
    expect(buttons(host)).toContain('Undo');
    await act(async () => {
      await vi.advanceTimersByTimeAsync(7_000);
    });
    expect(buttons(host)).toContain('Undo'); // still inside the window
    await act(async () => {
      await vi.advanceTimersByTimeAsync(6_000);
    });
    expect(buttons(host)).not.toContain('Undo');
    expect(host.textContent).toContain('Recorded.');
    render(null, host);
  });

  it('is not offered when the server gave no undo_until', async () => {
    const record = { kind: 'care' as const, id: 9, recorded_at: new Date().toISOString(), undo_until: null };
    const host = await mount(<CareNotice actions={stub({ notice: { kind: 'done', text: 'Recorded.', record, hint: null } })} />);
    expect(buttons(host)).not.toContain('Undo');
  });
});

describe('advice evidence', () => {
  it('shows a fact once when the advice and the advice-changed evidence both hold it as separate objects', async () => {
    const fact = { kind: 'reading', summary: 'Soil reported wet today at 07:55 by Anna', happened_at: null, member_id: 9, is_estimate: false, record_ref: 'reading:7' };
    const host = await mount(<AdviceView advice={advice({ evidence: [fact], estimates: [] })} extraEvidence={[{ ...fact }, { ...fact, record_ref: null }]} />);
    const lines = [...host.querySelectorAll('.evidence li')].map((li) => li.textContent);
    expect(lines.filter((l) => l?.includes('Soil reported wet'))).toHaveLength(1);
    // without a record_ref the wording is the key
    const bare = { ...fact, record_ref: null };
    unmountAll();
    const again = await mount(<AdviceView advice={advice({ evidence: [bare], estimates: [] })} extraEvidence={[{ ...bare }]} />);
    expect(again.querySelectorAll('.evidence li')).toHaveLength(1);
  });

  it('still lists distinct facts and keeps estimates apart', async () => {
    const a = { kind: 'reading', summary: 'A', happened_at: null, member_id: null, is_estimate: false, record_ref: 'reading:1' };
    const b = { ...a, summary: 'B', record_ref: 'care:2' };
    const host = await mount(<AdviceView advice={advice({ evidence: [a], estimates: [{ ...a, summary: 'Maybe', is_estimate: true, record_ref: null }] })} extraEvidence={[b]} />);
    expect([...host.querySelectorAll('.evidence li')].map((li) => li.textContent)).toEqual(['Fact A', 'Fact B', 'Estimate Maybe']);
  });
});

describe('every care write goes through the write queue', () => {
  const tick = async (ms: number): Promise<void> => {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(ms);
      for (let round = 0; round < 3; round++) {
        for (let i = 0; i < 10; i++) await new Promise<void>((resolve) => setImmediate(resolve));
        await vi.advanceTimersByTimeAsync(0);
      }
    });
  };

  it('counts claim, release, snooze and undo in the 4-per-10-s window like the rest', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'] });
    const state = { plant_id: 21, care_state_revision: 4, items: [] };
    const { calls } = installServer({
      'GET /api/me': { body: ADMIN },
      'POST /api/occurrences/101/claim': { body: state },
      'DELETE /api/occurrences/101/claim': { body: state },
      'POST /api/occurrences/101/snooze': { body: state },
      'POST /api/undo': { body: { result: 'undone', state: null } },
      'POST /api/occurrences/102/claim': { body: state },
    });
    let actions!: CareActions;
    function Harness(): null {
      actions = useCareActions(() => undefined);
      return null;
    }
    const host = document.createElement('div');
    await act(() => render(<Harness />, host));
    const writes = (): number => calls.filter((c) => c.method !== 'GET').length;
    const run = async (task: () => Promise<void>): Promise<void> => {
      void act(() => void task());
      await tick(0);
    };
    await run(() => actions.claim(item()));
    await run(() => actions.release(item()));
    await run(() => actions.snooze(item()));
    await run(() => actions.undo({ kind: 'care', id: 9, recorded_at: '2026-12-01T05:00:00Z', undo_until: null }));
    expect(writes()).toBe(4);
    await run(() => actions.claim(item({ occurrence_id: 102 })));
    expect(writes()).toBe(4); // the fifth waits for the window, however it is spelled
    await tick(10_100);
    expect(writes()).toBe(5);
    render(null, host);
  });

  it('words a refused undo', () => {
    expect(careError(new ApiError('refused', 'undo_expired', 409))).toBe('Too late to undo: the ten minutes have passed.');
    expect(careError(new ApiError('refused', 'not_open_yet', 409))).toBe('This task is not due yet.');
    for (const code of ['no_claim', 'unchanged', 'one_level_at_a_time', 'system_cannot_improve', 'not_pending']) {
      expect(careError(new ApiError('refused', code, 409))).not.toBe(code);
    }
  });
});
