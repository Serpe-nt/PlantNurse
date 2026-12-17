import { ApiError } from '../api';

// The server allows 5 writes per 10 s per member (web-api.md section 6). One under that, one at a time.
const WINDOW_MS = 10_000;
const MAX_WRITES = 4;
const sleep = (ms: number): Promise<void> => new Promise((resolve) => setTimeout(resolve, ms));

let chain: Promise<unknown> = Promise.resolve();
let stamps: number[] = [];
// An ID is kept only while its tap can still be retried; a later tap is a new act and gets a new one.
const RETRY_WINDOW_MS = 30_000;
const pending = new Map<string, { id: string; at: number }>();

/** Run a write after every earlier one finished, and never more than MAX_WRITES in any 10 s window. */
export function queueWrite<T>(send: () => Promise<T>): Promise<T> {
  const run = chain.then(async () => {
    for (;;) {
      const now = Date.now();
      stamps = stamps.filter((at) => now - at < WINDOW_MS);
      const oldest = stamps[0];
      if (stamps.length < MAX_WRITES || oldest === undefined) break;
      await sleep(oldest + WINDOW_MS - now + 25);
    }
    stamps.push(Date.now());
    return send();
  });
  chain = run.catch(() => undefined);
  return run;
}

const newOperationId = (): string => 'web:' + crypto.randomUUID();

// A failure that may have reached the server keeps its operation ID, so the retry of the same tap is a replay.
const mayHaveArrived = (error: unknown): boolean =>
  !(error instanceof ApiError) || error.kind === 'network' || error.kind === 'server' || error.kind === 'rate_limited';

/** One user tap: a client-generated operation ID, reused only while that tap is being retried. */
export async function write<T>(key: string, send: (operationId: string) => Promise<T>): Promise<T> {
  const kept = pending.get(key);
  const operationId = kept && Date.now() - kept.at < RETRY_WINDOW_MS ? kept.id : newOperationId();
  if (operationId !== kept?.id) pending.set(key, { id: operationId, at: Date.now() });
  try {
    const result = await queueWrite(() => send(operationId));
    pending.delete(key);
    return result;
  } catch (error) {
    if (!mayHaveArrived(error)) pending.delete(key);
    throw error;
  }
}

/** For tests. */
export function resetWrites(): void {
  chain = Promise.resolve();
  stamps = [];
  pending.clear();
}
