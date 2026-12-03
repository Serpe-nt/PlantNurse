import { useCallback, useEffect, useState } from 'preact/hooks';
import { loadImage, type PhotoSize } from './client';

export type Resource<T> =
  | { status: 'loading'; data: T | null; error: null; reload: () => void }
  | { status: 'ready'; data: T; error: null; reload: () => void }
  | { status: 'error'; data: T | null; error: unknown; reload: () => void };

/** Load once and on reload(); data from the last success stays while a reload runs or fails. */
export function useResource<T>(load: () => Promise<T>, deps: readonly unknown[] = []): Resource<T> {
  const [state, setState] = useState<{ data: T | null; error: unknown; status: 'loading' | 'ready' | 'error' }>({
    data: null,
    error: null,
    status: 'loading',
  });
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let live = true;
    setState((s) => ({ ...s, status: 'loading', error: null }));
    load().then(
      (data) => live && setState({ data, error: null, status: 'ready' }),
      (error: unknown) => live && setState((s) => ({ ...s, error, status: 'error' })),
    );
    return () => {
      live = false;
    };
  }, [tick, ...deps]);
  const reload = useCallback(() => setTick((n) => n + 1), []);
  return { ...state, reload } as Resource<T>;
}

/** A photo as a blob: URL, revoked when the image leaves the screen. */
export function useImage(photoId: number | null, size: PhotoSize = 'thumbnail'): { url: string | null; failed: boolean } {
  const [state, setState] = useState<{ url: string | null; failed: boolean }>({ url: null, failed: false });
  useEffect(() => {
    if (photoId === null) return undefined;
    let url: string | null = null;
    let live = true;
    setState({ url: null, failed: false });
    loadImage(photoId, size).then(
      (loaded) => {
        if (live) {
          url = loaded;
          setState({ url: loaded, failed: false });
        } else URL.revokeObjectURL(loaded);
      },
      () => live && setState({ url: null, failed: true }),
    );
    return () => {
      live = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [photoId, size]);
  return state;
}
