import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { h, render } from 'preact';
import { act } from 'preact/test-utils';
import { afterEach, describe, expect, it } from 'vitest';
import type { CareActions } from './actions';
import { CareNotice } from './CareNotice';

const stub = (over: Partial<CareActions> = {}): CareActions => ({
  notice: null, busy: false, error: null, dismiss: () => undefined, complete: async () => undefined, override: async () => undefined,
  waterToo: async () => undefined, claim: async () => undefined, release: async () => undefined, snooze: async () => undefined,
  care: async () => undefined, reading: async () => undefined, growth: async () => undefined, acknowledge: async () => undefined,
  undo: async () => undefined, ...over,
});

let host: HTMLElement | null = null;
afterEach(() => {
  if (host) render(null, host);
  host?.remove();
  host = null;
});

describe('Q35 M080.a11y.1: CareNotice live region', () => {
  it('is mounted before the notice and is the same element that receives it', async () => {
    host = document.createElement('div');
    document.body.appendChild(host);
    await act(() => render(h(CareNotice, { actions: stub() }), host as HTMLElement));
    const live = host.querySelector('[role="status"][aria-live="polite"]');
    expect(live).not.toBeNull();
    expect(live?.textContent).toBe('');
    await act(() => render(h(CareNotice, { actions: stub({ error: 'Could not save' }) }), host as HTMLElement));
    expect(host.querySelector('[role="status"][aria-live="polite"]')).toBe(live);
    expect(live?.textContent).toContain('Could not save');
  });

  it('keeps the notice card sticky: the live region is the sticky element, not its child', async () => {
    host = document.createElement('div');
    document.body.appendChild(host);
    await act(() => render(h(CareNotice, { actions: stub({ error: 'Could not save' }) }), host as HTMLElement));
    const live = host.querySelector('[role="status"][aria-live="polite"]');
    expect(live?.classList.contains('notice-live')).toBe(true);
    expect(live?.querySelector('.notice')).not.toBeNull();
    // A sticky element only moves inside its parent, so a sticky card inside a card-high wrapper cannot stick.
    const css = readFileSync(resolve(process.cwd(), 'src/care/care.css'), 'utf8');
    const rule = (selector: string): string => new RegExp(`(?:^|\\n)${selector.replace('.', '\\.')}\\s*\\{([^}]*)\\}`).exec(css)?.[1] ?? '';
    expect(rule('.notice-live')).toMatch(/position:\s*sticky/);
    expect(rule('.notice-live')).toMatch(/top:\s*var\(--safe-top\)/);
    expect(rule('.notice')).not.toMatch(/position:\s*sticky/);
  });
});
