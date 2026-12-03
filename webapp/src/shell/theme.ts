import type { Insets, TelegramWebApp } from './telegram';

const toVar = (key: string): string => '--tg-' + key.replace(/_/g, '-');

/** Copy Telegram's theme parameters to CSS variables and mark light or dark on <html>. */
export function applyTheme(tg: TelegramWebApp, root: HTMLElement = document.documentElement): void {
  root.dataset.theme = tg.colorScheme;
  for (const [key, value] of Object.entries(tg.themeParams)) {
    if (value) root.style.setProperty(toVar(key), value);
  }
}

export function applyInsets(tg: TelegramWebApp, root: HTMLElement = document.documentElement): void {
  const zero: Insets = { top: 0, bottom: 0, left: 0, right: 0 };
  const device = tg.safeAreaInset ?? zero;
  const content = tg.contentSafeAreaInset ?? zero;
  for (const side of ['top', 'bottom', 'left', 'right'] as const) {
    root.style.setProperty('--safe-' + side, device[side] + content[side] + 'px');
  }
}

/** Without Telegram (a desktop browser) follow the system scheme. Returns a function that stops listening. */
function followSystemScheme(root: HTMLElement): () => void {
  const query = window.matchMedia?.('(prefers-color-scheme: dark)');
  if (!query) return () => undefined;
  const set = (): void => {
    root.dataset.theme = query.matches ? 'dark' : 'light';
  };
  set();
  query.addEventListener('change', set);
  return () => query.removeEventListener('change', set);
}

/** Apply the theme and insets now and again on themeChanged, safeAreaChanged and contentSafeAreaChanged. */
export function initTheme(tg: TelegramWebApp | undefined, root: HTMLElement = document.documentElement): () => void {
  if (!tg) return followSystemScheme(root);
  const theme = (): void => applyTheme(tg, root);
  const insets = (): void => applyInsets(tg, root);
  theme();
  insets();
  tg.onEvent('themeChanged', theme);
  tg.onEvent('safeAreaChanged', insets);
  tg.onEvent('contentSafeAreaChanged', insets);
  return () => {
    tg.offEvent('themeChanged', theme);
    tg.offEvent('safeAreaChanged', insets);
    tg.offEvent('contentSafeAreaChanged', insets);
  };
}
