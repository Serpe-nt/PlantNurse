import { render } from 'preact';
import { act } from 'preact/test-utils';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ADMIN, installServer, spotOut } from '../../editor/testing';
import { fakeWebApp, installWebApp } from '../../shell/testing';
import { OutdoorSpot } from './OutdoorSpot';

const tick = (): Promise<void> => act(() => new Promise<void>((resolve) => setTimeout(resolve, 0)));

describe('Q40 M085.a11y.2: focus after a Save conflict', () => {
  beforeEach(() => installWebApp(fakeWebApp()));
  afterEach(() => vi.unstubAllGlobals());

  it('moves to the conflict notice, not the page body', async () => {
    const host = document.createElement('div');
    document.body.append(host);
    installServer({
      'GET /api/me': { body: ADMIN },
      'GET /api/plants/31/outdoor': { body: spotOut() },
      'PUT /api/plants/31/outdoor': { status: 409, body: { error: 'conflict', reason: 'room_revision', current: spotOut({ room_revision: 9, facing_deg: 90 }) } },
    });
    await act(() => render(<OutdoorSpot params={{ id: '31' }} />, host));
    await tick();
    await tick();
    const buttons = (): HTMLButtonElement[] => [...host.querySelectorAll('button')];
    await act(() => buttons().find((b) => b.textContent?.trim() === 'S')?.click());
    const save = buttons().find((b) => b.textContent?.trim() === 'Save') as HTMLButtonElement;
    save.focus();
    await act(() => save.click());
    await tick();
    await tick();
    const notice = host.querySelector('[role="alert"]');
    expect(notice?.textContent).toContain('Someone else changed this spot');
    expect(document.activeElement).toBe(notice);
    await act(() => render(null, host));
    host.remove();
  });
});
