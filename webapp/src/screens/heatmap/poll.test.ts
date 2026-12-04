import { describe, expect, it } from 'vitest';
import { GIVE_UP_AFTER_MS, pollDelay } from './poll';

describe('the preparing back-off', () => {
  it('asks after 2 s, then 5 s, then every 15 s', () => {
    expect([0, 1, 2, 3, 10].map((n) => pollDelay(n, 1000))).toEqual([2000, 5000, 15_000, 15_000, 15_000]);
  });
  it('stops after 5 minutes', () => {
    expect(pollDelay(9, GIVE_UP_AFTER_MS - 1)).toBe(15_000);
    expect(pollDelay(9, GIVE_UP_AFTER_MS)).toBeNull();
    expect(GIVE_UP_AFTER_MS).toBe(300_000);
  });
});
