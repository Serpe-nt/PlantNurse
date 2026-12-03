import type { Route } from '../routes';

/** Where the app is served (web-api.md section 2); the same value as `base` in vite.config.ts. */
export const BASE = '/app/';

export interface Match {
  route: Route;
  params: Record<string, string>;
}

export function matchRoute(list: readonly Route[], path: string): Match | null {
  const parts = path.split('/').filter(Boolean);
  for (const route of list) {
    const pattern = route.path.split('/').filter(Boolean);
    if (pattern.length !== parts.length) continue;
    const params: Record<string, string> = {};
    const ok = pattern.every((segment, i) => {
      const part = parts[i] as string;
      if (!segment.startsWith(':')) return segment === part;
      params[segment.slice(1)] = decodeURIComponent(part);
      return true;
    });
    if (ok) return { route, params };
  }
  return null;
}

/** A start_param from a startapp link: room_<id> or plant_<id> with a positive integer id; anything else is Home. */
export function routeForStartParam(param: string | undefined): string | null {
  const found = /^(room|plant)_([1-9][0-9]{0,14})$/.exec(param ?? '');
  if (!found) return null;
  return `/${found[1] === 'room' ? 'rooms' : 'plants'}/${found[2]}`;
}
