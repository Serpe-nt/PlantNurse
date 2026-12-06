import { describe, expect, it } from 'vitest';
import { formatDay, formatInstantDay } from './format';

describe('formatInstantDay', () => {
  it('shows the household day of an instant, not its UTC day', () => {
    // 00:30 on 1 Dec in Berlin is still 30 Nov in UTC
    expect(formatInstantDay('2026-11-30T23:30:00Z', 'Europe/Berlin')).toBe(formatDay('2026-12-01'));
    expect(formatInstantDay('2026-11-30T23:30:00Z', 'UTC')).toBe(formatDay('2026-11-30'));
  });
});
