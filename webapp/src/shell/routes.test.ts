import { mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { createServer } from 'vite';
import { describe, expect, it } from 'vitest';
import { collectRoutes, hasRoute, routes } from '../routes';

const component = (() => null) as never;

describe('route discovery', () => {
  it('finds the Home route from screens/home/route.ts', () => {
    expect(routes.map((r) => r.path)).toContain('/');
    expect(hasRoute('/')).toBe(true);
  });

  it('hasRoute answers for the registry it is given, whatever screens exist', () => {
    const list = [{ path: '/dashboard', component }];
    expect(hasRoute('/dashboard', list)).toBe(true);
    expect(hasRoute('/rooms', list)).toBe(false);
    expect(hasRoute('/dashboard', [])).toBe(false);
  });

  it('keeps routes in file-path order and skips modules without one', () => {
    const found = collectRoutes({
      './screens/rooms/route.ts': { route: { path: '/rooms', component } },
      './screens/a/route.ts': { route: { path: '/a', component } },
      './screens/none/route.ts': {},
    });
    expect(found.map((r) => r.path)).toEqual(['/a', '/rooms']);
  });

  it('picks up a new screens/*/route.ts without editing routes.ts', async () => {
    const root = process.cwd(); // vitest runs from webapp/
    const dir = `${root}/src/screens/__probe__/`;
    mkdirSync(dir, { recursive: true });
    // A fresh Vite server resolves the glob again, as a build would.
    const server = await createServer({
      root,
      appType: 'custom',
      logLevel: 'silent',
      server: { middlewareMode: true, watch: null },
    });
    try {
      writeFileSync(
        `${dir}route.ts`,
        "export const route = { path: '/__probe__/:id', component: () => null };\n",
      );
      const fresh = (await server.ssrLoadModule('/src/routes.ts')) as typeof import('../routes');
      expect(fresh.hasRoute('/__probe__/:id')).toBe(true);
      expect(fresh.hasRoute('/')).toBe(true);
    } finally {
      await server.close();
      rmSync(dir, { recursive: true, force: true });
    }
  });
});
