import type { ComponentChildren, JSX } from 'preact';
import { useEffect, useState } from 'preact/hooks';
import { BASE, routeForStartParam } from './paths';
import { getWebApp, type TelegramWebApp } from './telegram';

const listeners = new Set<() => void>();

/**
 * The in-app path. Only the pathname counts: Telegram's launch parameters (tgWebApp... in the query or
 * the fragment) are ignored and never reach the server or a log.
 */
export function currentPath(loc: Pick<Location, 'pathname'> = location): string {
  let path = loc.pathname;
  if (path.startsWith(BASE)) path = '/' + path.slice(BASE.length);
  else if (path === BASE.slice(0, -1)) path = '/';
  return path.length > 1 ? path.replace(/\/+$/, '') : path;
}

function depth(): number {
  const state: unknown = history.state;
  const idx = (state as { idx?: unknown } | null)?.idx;
  return typeof idx === 'number' ? idx : 0;
}

const urlFor = (path: string): string => BASE + path.replace(/^\//, '');
const notify = (): void => listeners.forEach((fn) => fn());

export function navigate(path: string): void {
  if (path === currentPath()) return;
  history.pushState({ idx: depth() + 1 }, '', urlFor(path));
  window.scrollTo(0, 0);
  notify();
}

/** Show the BackButton when there is history inside the app; its click goes back one step. */
function bindBackButton(tg: TelegramWebApp): () => void {
  const back = (): void => history.back();
  const sync = (): void => (depth() > 0 ? tg.BackButton.show() : tg.BackButton.hide());
  tg.BackButton.onClick(back);
  listeners.add(sync);
  sync();
  return () => {
    listeners.delete(sync);
    tg.BackButton.offClick(back);
    tg.BackButton.hide();
  };
}

/**
 * Start listening: popstate, the BackButton, and the start_param deep link (Home first, then the target,
 * so Back returns to Home). Returns a function that stops everything.
 */
export function startRouter(tg: TelegramWebApp | undefined = getWebApp()): () => void {
  const onPop = (): void => notify();
  window.addEventListener('popstate', onPop);
  const target = currentPath() === '/' ? routeForStartParam(tg?.initDataUnsafe.start_param) : null;
  if (target) {
    history.replaceState({ idx: 0 }, '', urlFor('/'));
    history.pushState({ idx: 1 }, '', urlFor(target));
  } else if (history.state === null) {
    history.replaceState({ idx: 0 }, '', urlFor(currentPath()));
  }
  const unbind = tg ? bindBackButton(tg) : () => undefined;
  notify();
  return () => {
    window.removeEventListener('popstate', onPop);
    unbind();
  };
}

export function useRoutePath(): string {
  const [path, setPath] = useState(currentPath());
  useEffect(() => {
    const update = (): void => setPath(currentPath());
    listeners.add(update);
    update();
    return () => void listeners.delete(update);
  }, []);
  return path;
}

interface LinkProps {
  href: string;
  class?: string;
  children: ComponentChildren;
}

/** An in-app link: a real anchor under /app/, taken without a page load. */
export function Link({ href, class: className, children }: LinkProps): JSX.Element {
  const onClick = (event: MouseEvent): void => {
    if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey) return;
    event.preventDefault();
    navigate(href);
  };
  return (
    <a class={className} href={urlFor(href)} onClick={onClick}>
      {children}
    </a>
  );
}
