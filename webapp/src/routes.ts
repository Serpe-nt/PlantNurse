import type { ComponentType } from 'preact';

export interface RouteProps {
  params: Record<string, string>;
}

/** What a screen's route.ts exports: a path pattern such as "/rooms/:id" and its component. */
export interface Route {
  path: string;
  component: ComponentType<RouteProps>;
}

interface RouteModule {
  route?: Route;
}

/** The routes of every module that exports one, in file-path order. */
export function collectRoutes(modules: Record<string, RouteModule>): Route[] {
  return Object.keys(modules)
    .sort()
    .flatMap((file) => {
      const route = modules[file]?.route;
      return route ? [route] : [];
    });
}

// Later tasks add a folder under screens/ with a route.ts; this file is never edited for them.
export const routes: Route[] = collectRoutes(
  import.meta.glob<RouteModule>('./screens/*/route.ts', { eager: true }),
);

export function hasRoute(path: string, list: readonly Route[] = routes): boolean {
  return list.some((route) => route.path === path);
}
