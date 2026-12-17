import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '../api';
import { queueWrite, resetWrites, write } from './writes';

beforeEach(() => {
  resetWrites();
  vi.useFakeTimers();
});
afterEach(() => vi.useRealTimers());

describe('writes go one at a time and under the server limit', () => {
  it('never starts a write before the one ahead of it finished', async () => {
    const log: string[] = [];
    const slow = (name: string, ms: number) => () =>
      new Promise<string>((resolve) => {
        log.push('start ' + name);
        setTimeout(() => {
          log.push('end ' + name);
          resolve(name);
        }, ms);
      });
    const first = queueWrite(slow('a', 100));
    const second = queueWrite(slow('b', 10));
    await vi.advanceTimersByTimeAsync(200);
    await Promise.all([first, second]);
    expect(log).toEqual(['start a', 'end a', 'start b', 'end b']);
  });

  it('holds the fifth write of a burst until the 10 s window has room (the server allows 5, we send 4)', async () => {
    const started: number[] = [];
    const t0 = Date.now();
    const sends = Array.from({ length: 5 }, () => queueWrite(async () => void started.push(Date.now() - t0)));
    await vi.advanceTimersByTimeAsync(1);
    expect(started).toHaveLength(4);
    await vi.advanceTimersByTimeAsync(10_100);
    await Promise.all(sends);
    expect(started).toHaveLength(5);
    expect(started[4]).toBeGreaterThanOrEqual(10_000);
  });

  it('keeps one operation ID while a tap is retried after a failure that may have arrived, and renews it after success', async () => {
    const seen: string[] = [];
    const net = new ApiError('network', 'x', 0);
    await expect(write('k', async (id) => (seen.push(id), Promise.reject(net)))).rejects.toBe(net);
    await write('k', async (id) => void seen.push(id));
    await write('k', async (id) => void seen.push(id));
    expect(seen[0]).toBe(seen[1]);
    expect(seen[2]).not.toBe(seen[1]);
    expect(seen[0]).toMatch(/^web:[0-9a-f-]{36}$/);
  });

  it('starts a new operation for a tap made long after an ambiguous failure, so the new care is recorded', async () => {
    const seen: string[] = [];
    const net = new ApiError('server', 'x', 500);
    await expect(write('k', async (id) => (seen.push(id), Promise.reject(net)))).rejects.toBe(net);
    await vi.advanceTimersByTimeAsync(31_000);
    await write('k', async (id) => void seen.push(id));
    expect(seen[1]).not.toBe(seen[0]);
  });

  it('starts a new operation after a definite refusal', async () => {
    const seen: string[] = [];
    const refusal = new ApiError('validation', 'x', 422);
    await expect(write('k', async (id) => (seen.push(id), Promise.reject(refusal)))).rejects.toBe(refusal);
    await write('k', async (id) => void seen.push(id));
    expect(seen[0]).not.toBe(seen[1]);
  });
});
