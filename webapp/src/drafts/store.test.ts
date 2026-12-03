import { describe, expect, it, vi } from 'vitest';
import { DraftStore, deviceBackend, localBackend, type KeyValue } from './store';
import { fakeWebApp } from '../shell/testing';

interface Data {
  name: string;
}
const isData = (d: unknown): d is Data => typeof (d as Data | null)?.name === 'string';

/** A localStorage stand-in whose calls can be made to throw. */
function memory(): Storage & { broken: boolean; map: Map<string, string> } {
  const map = new Map<string, string>();
  const guard = <T>(fn: () => T): T => {
    if (storage.broken) throw new DOMException('blocked', 'SecurityError');
    return fn();
  };
  const storage = {
    broken: false,
    map,
    get length() {
      return map.size;
    },
    key: (i: number) => [...map.keys()][i] ?? null,
    clear: () => map.clear(),
    getItem: (k: string) => guard(() => map.get(k) ?? null),
    setItem: (k: string, v: string) => guard(() => void map.set(k, v)),
    removeItem: (k: string) => guard(() => void map.delete(k)),
  };
  return storage;
}

const at = (iso: string) => () => new Date(iso);

describe('the draft store', () => {
  it('saves on change and restores after a simulated reload', async () => {
    const storage = memory();
    const before = new DraftStore<Data>([localBackend(() => storage)], 7, 3, isData, at('2026-12-01T10:00:00Z'));
    await before.save(4, { name: 'first' });
    await before.save(4, { name: 'second' }); // every change writes
    // a reload: a new store over the same storage
    const after = new DraftStore<Data>([localBackend(() => storage)], 7, 3, isData);
    expect(await after.latest()).toEqual({
      version: 1,
      member_id: 7,
      room_id: 3,
      start_revision: 4,
      saved_at: '2026-12-01T10:00:00.000Z',
      data: { name: 'second' },
    });
  });

  it('keys by member, room and starting revision, and never by credentials', async () => {
    const storage = memory();
    const store = new DraftStore<Data>([localBackend(() => storage)], 7, 3, isData);
    await store.save(4, { name: 'x' });
    expect([...storage.map.keys()].sort()).toEqual(['pn_draft_7_3_4', 'pn_draft_7_3_index']);
    expect(await new DraftStore<Data>([localBackend(() => storage)], 8, 3, isData).latest()).toBeNull();
    expect(await new DraftStore<Data>([localBackend(() => storage)], 7, 9, isData).latest()).toBeNull();
    expect(JSON.stringify([...storage.map.values()])).not.toMatch(/initData|hash=|tma/i);
  });

  it('keeps one draft per room: a newer revision replaces the older one', async () => {
    const storage = memory();
    const store = new DraftStore<Data>([localBackend(() => storage)], 1, 1, isData);
    await store.save(2, { name: 'old' });
    await store.save(5, { name: 'new' });
    expect([...storage.map.keys()].sort()).toEqual(['pn_draft_1_1_5', 'pn_draft_1_1_index']);
    expect((await store.latest())?.start_revision).toBe(5);
  });

  it('clears on a successful save', async () => {
    const storage = memory();
    const store = new DraftStore<Data>([localBackend(() => storage)], 1, 1, isData);
    await store.save(2, { name: 'x' });
    await store.clear();
    expect(storage.map.size).toBe(0);
    expect(await store.latest()).toBeNull();
  });

  it('survives localStorage throwing on every call', async () => {
    const storage = memory();
    storage.broken = true;
    const store = new DraftStore<Data>([localBackend(() => storage)], 1, 1, isData);
    await expect(store.save(1, { name: 'x' })).resolves.toBeUndefined();
    await expect(store.latest()).resolves.toBeNull();
    await expect(store.clear()).resolves.toBeUndefined();
    const absent = localBackend(() => {
      throw new Error('no storage at all');
    });
    await expect(absent.get('k')).resolves.toBeNull();
  });

  it('treats damaged or foreign records as no draft', async () => {
    const storage = memory();
    storage.map.set('pn_draft_1_1_index', '[3]');
    storage.map.set('pn_draft_1_1_3', '{not json');
    const store = new DraftStore<Data>([localBackend(() => storage)], 1, 1, isData);
    expect(await store.latest()).toBeNull();
    storage.map.set('pn_draft_1_1_3', JSON.stringify({ version: 1, start_revision: 3, saved_at: 'x', data: { name: 'a' } }));
    expect(await store.latest()).toBeNull(); // saved_at is not a date
    storage.map.set('pn_draft_1_1_3', JSON.stringify({ version: 1, start_revision: 3, saved_at: '2026-12-01T10:00:00Z', data: 5 }));
    expect(await store.latest()).toBeNull(); // the payload is not what the editor writes
  });

  it('takes the newest of several backends', async () => {
    const a = memory();
    const b = memory();
    await new DraftStore<Data>([localBackend(() => a)], 1, 1, isData, at('2026-12-01T10:00:00Z')).save(1, { name: 'older' });
    await new DraftStore<Data>([localBackend(() => b)], 1, 1, isData, at('2026-12-01T11:00:00Z')).save(1, { name: 'newer' });
    const both = new DraftStore<Data>([localBackend(() => a), localBackend(() => b)], 1, 1, isData);
    expect((await both.latest())?.data.name).toBe('newer');
  });

  it('runs writes in order, so the last change is the one kept', async () => {
    const slow: KeyValue & { data: Map<string, string> } = {
      data: new Map(),
      get: async (k) => slow.data.get(k) ?? null,
      set: async (k, v) => {
        await new Promise((r) => setTimeout(r, k.endsWith('index') ? 0 : 5));
        slow.data.set(k, v);
      },
      remove: async (k) => void slow.data.delete(k),
    };
    const store = new DraftStore<Data>([slow], 1, 1, isData);
    await Promise.all([store.save(1, { name: 'a' }), store.save(1, { name: 'b' }), store.save(1, { name: 'c' })]);
    expect((await store.latest())?.data.name).toBe('c');
  });
});

describe('Telegram DeviceStorage', () => {
  it('is used where the client has it, through its callbacks', async () => {
    const items = new Map<string, string>();
    const device = {
      setItem: vi.fn((k: string, v: string, cb?: (e: unknown, s?: boolean) => void) => {
        items.set(k, v);
        cb?.(null, true);
      }),
      getItem: vi.fn((k: string, cb: (e: unknown, v?: string | null) => void) => cb(null, items.get(k) ?? null)),
      removeItem: vi.fn((k: string, cb?: (e: unknown, r?: boolean) => void) => {
        items.delete(k);
        cb?.(null, true);
      }),
    };
    const backend = deviceBackend(Object.assign(fakeWebApp(), { DeviceStorage: device }));
    expect(backend).not.toBeNull();
    const store = new DraftStore<Data>([backend as KeyValue], 2, 2, isData);
    await store.save(1, { name: 'on device' });
    expect((await store.latest())?.data.name).toBe('on device');
    await store.clear();
    expect(items.size).toBe(0);
  });

  it('is absent on an older client, and a failing call resolves instead of throwing', async () => {
    expect(deviceBackend(fakeWebApp())).toBeNull();
    const broken = deviceBackend(
      Object.assign(fakeWebApp(), {
        DeviceStorage: {
          setItem: () => {
            throw new Error('boom');
          },
          getItem: (_k: string, cb: (e: unknown) => void) => cb(new Error('denied')),
          removeItem: () => undefined,
        },
      }),
    ) as KeyValue;
    await expect(broken.set('k', 'v')).resolves.toBeUndefined();
    await expect(broken.get('k')).resolves.toBeNull();
  });
});
