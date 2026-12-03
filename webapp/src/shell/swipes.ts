import { useEffect } from 'preact/hooks';
import { getWebApp, type TelegramWebApp } from './telegram';

/** Disable (or re-enable) Telegram's vertical swipe-to-close. Bot API 7.7+; a no-op on older clients. */
export function setVerticalSwipes(tg: TelegramWebApp | undefined, enabled: boolean): void {
  const call = enabled ? tg?.enableVerticalSwipes : tg?.disableVerticalSwipes;
  call?.call(tg);
}

/** For a screen that drags: swipes are off while it is mounted. */
export function useNoVerticalSwipes(active = true): void {
  useEffect(() => {
    if (!active) return undefined;
    const tg = getWebApp();
    setVerticalSwipes(tg, false);
    return () => setVerticalSwipes(tg, true);
  }, [active]);
}
