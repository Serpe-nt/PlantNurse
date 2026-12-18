// Unsaved room edits survive a closed app and an expired session. Written on every change, keyed by
// member, room and the room revision the edit started from. Nothing here ever holds initData: a draft is
// only the geometry the person was editing. Every storage call is guarded; a failing store loses the
// draft, never the editor.
import { getWebApp, type TelegramWebApp } from '../shell/telegram';

export interface KeyValue {
  get(key: string): Promise<string | null>;
  set(key: string, value: string): Promise<void>;
  remove(key: string): Promise<void>;
}

export interface DraftRecord<T> {
  version: 1;
  member_id: number;
  room_id: number;
  start_revision: number;
  saved_at: string; // ISO instant
  base_window_ids?: number[]; // the windows the server had when the edit started: a restore keeps the ones added since
  data: T;
}

/** window.localStorage behind try/catch: it throws when storage is blocked or full. */
export function localBackend(storage: () => Storage = () => window.localStorage): KeyValue {
  return {
    get: async (key) => {
      try {
        return storage().getItem(key);
      } catch {
        return null;
      }
    },
    set: async (key, value) => {
      try {
        storage().setItem(key, value);
      } catch {
        // storage blocked or full: this draft is lost, editing goes on
      }
    },
    remove: async (key) => {
      try {
        storage().removeItem(key);
      } catch {
        // nothing to remove from a storage that does not work
      }
    },
  };
}

interface TgDeviceStorage {
  setItem(key: string, value: string, callback?: (error: unknown, stored?: boolean) => void): void;
  getItem(key: string, callback: (error: unknown, value?: string | null) => void): void;
  removeItem(key: string, callback?: (error: unknown, removed?: boolean) => void): void;
}

/** Telegram DeviceStorage (Bot API 9.0+), or null on a client without it. */
export function deviceBackend(tg: TelegramWebApp | undefined = getWebApp()): KeyValue | null {
  const device = (tg as (TelegramWebApp & { DeviceStorage?: TgDeviceStorage }) | undefined)?.DeviceStorage;
  if (!device) return null;
  const call = <R>(run: (done: (error: unknown, value?: R) => void) => void, fallback: R): Promise<R> =>
    new Promise((resolve) => {
      try {
        run((error, value) => resolve(error || value === undefined ? fallback : value));
      } catch {
        resolve(fallback);
      }
    });
  return {
    get: (key) => call<string | null>((done) => device.getItem(key, done), null),
    set: async (key, value) => void (await call<boolean>((done) => device.setItem(key, value, done), false)),
    remove: async (key) => void (await call<boolean>((done) => device.removeItem(key, done), false)),
  };
}

export function defaultBackends(): KeyValue[] {
  const device = deviceBackend();
  return device ? [localBackend(), device] : [localBackend()];
}

function parseRecord<T>(text: string | null, isData: (data: unknown) => data is T): DraftRecord<T> | null {
  if (text === null) return null;
  try {
    const record = JSON.parse(text) as Partial<DraftRecord<unknown>> | null;
    if (
      record?.version === 1 &&
      typeof record.start_revision === 'number' &&
      typeof record.saved_at === 'string' &&
      Number.isFinite(Date.parse(record.saved_at)) &&
      (record.base_window_ids === undefined ||
        (Array.isArray(record.base_window_ids) && record.base_window_ids.every((n) => typeof n === 'number'))) &&
      isData(record.data)
    ) {
      return record as DraftRecord<T>;
    }
  } catch {
    // a damaged draft is the same as no draft
  }
  return null;
}

export class DraftStore<T> {
  private queue: Promise<void> = Promise.resolve(); // writes run one after another, in call order

  constructor(
    private readonly backends: readonly KeyValue[],
    private readonly memberId: number,
    private readonly roomId: number,
    private readonly isData: (data: unknown) => data is T,
    private readonly now: () => Date = () => new Date(),
  ) {}

  private key(revision: number): string {
    return `pn_draft_${this.memberId}_${this.roomId}_${revision}`;
  }

  private get indexKey(): string {
    return `pn_draft_${this.memberId}_${this.roomId}_index`;
  }

  private async revisions(backend: KeyValue): Promise<number[]> {
    try {
      const listed = JSON.parse((await backend.get(this.indexKey)) ?? '[]') as unknown;
      return Array.isArray(listed) ? listed.filter((n): n is number => typeof n === 'number') : [];
    } catch {
      return [];
    }
  }

  private enqueue(job: () => Promise<void>): Promise<void> {
    this.queue = this.queue.then(job, job);
    return this.queue;
  }

  /** Write the draft for the revision the edit started from; any older draft of this room is replaced. */
  save(startRevision: number, data: T, baseWindowIds?: readonly number[]): Promise<void> {
    const record: DraftRecord<T> = {
      version: 1,
      member_id: this.memberId,
      room_id: this.roomId,
      start_revision: startRevision,
      saved_at: this.now().toISOString(),
      ...(baseWindowIds ? { base_window_ids: [...baseWindowIds] } : {}),
      data,
    };
    const text = JSON.stringify(record);
    return this.enqueue(async () => {
      await Promise.all(
        this.backends.map(async (backend) => {
          const old = await this.revisions(backend);
          await backend.set(this.key(startRevision), text);
          await backend.set(this.indexKey, JSON.stringify([startRevision]));
          await Promise.all(old.filter((rev) => rev !== startRevision).map((rev) => backend.remove(this.key(rev))));
        }),
      );
    });
  }

  /** The newest draft of this room by this member, or null. */
  async latest(): Promise<DraftRecord<T> | null> {
    const found: DraftRecord<T>[] = [];
    for (const backend of this.backends) {
      for (const revision of await this.revisions(backend)) {
        const record = parseRecord(await backend.get(this.key(revision)), this.isData);
        if (record) found.push(record);
      }
    }
    found.sort((a, b) => Date.parse(b.saved_at) - Date.parse(a.saved_at));
    return found[0] ?? null;
  }

  /** After a successful save (or a discard): remove every draft of this room. */
  clear(): Promise<void> {
    return this.enqueue(async () => {
      await Promise.all(
        this.backends.map(async (backend) => {
          for (const revision of await this.revisions(backend)) await backend.remove(this.key(revision));
          await backend.remove(this.indexKey);
        }),
      );
    });
  }
}
