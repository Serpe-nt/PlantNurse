import { afterEach, describe, expect, it } from 'vitest';
import { fakeWebApp } from './testing';
import { initTheme } from './theme';

const root = document.documentElement;
let stop: () => void = () => undefined;

afterEach(() => {
  stop();
  root.removeAttribute('data-theme');
  root.removeAttribute('style');
});

describe('theme', () => {
  it('follows themeChanged in light and dark', () => {
    const tg = fakeWebApp({ colorScheme: 'light', themeParams: { bg_color: '#ffffff', hint_color: '#999999' } });
    stop = initTheme(tg);
    expect(root.dataset.theme).toBe('light');
    expect(root.style.getPropertyValue('--tg-bg-color')).toBe('#ffffff');
    tg.colorScheme = 'dark';
    tg.themeParams = { bg_color: '#17212b', hint_color: '#708499' };
    tg.emit('themeChanged');
    expect(root.dataset.theme).toBe('dark');
    expect(root.style.getPropertyValue('--tg-bg-color')).toBe('#17212b');
    expect(root.style.getPropertyValue('--tg-hint-color')).toBe('#708499');
  });

  it('stops listening when disposed', () => {
    const tg = fakeWebApp();
    initTheme(tg)();
    tg.colorScheme = 'dark';
    tg.emit('themeChanged');
    expect(root.dataset.theme).toBe('light');
  });

  it('adds device and content safe-area insets and follows both change events', () => {
    const tg = fakeWebApp({
      safeAreaInset: { top: 10, bottom: 20, left: 0, right: 0 },
      contentSafeAreaInset: { top: 44, bottom: 0, left: 0, right: 0 },
    });
    stop = initTheme(tg);
    expect(root.style.getPropertyValue('--safe-top')).toBe('54px');
    expect(root.style.getPropertyValue('--safe-bottom')).toBe('20px');
    tg.safeAreaInset = { top: 0, bottom: 34, left: 0, right: 0 };
    tg.emit('safeAreaChanged');
    expect(root.style.getPropertyValue('--safe-bottom')).toBe('34px');
    tg.contentSafeAreaInset = { top: 0, bottom: 0, left: 0, right: 0 };
    tg.emit('contentSafeAreaChanged');
    expect(root.style.getPropertyValue('--safe-top')).toBe('0px');
  });

  it('works without Telegram', () => {
    stop = initTheme(undefined);
    expect(['light', 'dark']).toContain(root.dataset.theme ?? 'light');
  });
});
