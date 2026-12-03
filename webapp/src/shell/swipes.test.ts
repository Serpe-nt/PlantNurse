import { describe, expect, it, vi } from 'vitest';
import { setVerticalSwipes } from './swipes';
import { fakeWebApp } from './testing';

describe('vertical swipes', () => {
  it('calls disableVerticalSwipes and enableVerticalSwipes when present', () => {
    const disable = vi.fn();
    const enable = vi.fn();
    const tg = fakeWebApp({ disableVerticalSwipes: disable, enableVerticalSwipes: enable });
    setVerticalSwipes(tg, false);
    expect(disable).toHaveBeenCalledOnce();
    setVerticalSwipes(tg, true);
    expect(enable).toHaveBeenCalledOnce();
  });

  it('is a no-op when the client does not have them', () => {
    expect(() => setVerticalSwipes(fakeWebApp(), false)).not.toThrow();
    expect(() => setVerticalSwipes(fakeWebApp(), true)).not.toThrow();
    expect(() => setVerticalSwipes(undefined, false)).not.toThrow();
  });
});
