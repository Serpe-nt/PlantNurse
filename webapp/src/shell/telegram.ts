// The part of Telegram.WebApp the app uses. Every member that arrived after Bot API 6.0 is optional.
export type ColorScheme = 'light' | 'dark';

export interface Insets {
  top: number;
  bottom: number;
  left: number;
  right: number;
}

export interface ThemeParams {
  [key: string]: string | undefined;
}

export interface TgButton {
  show(): void;
  hide(): void;
  onClick(fn: () => void): void;
  offClick(fn: () => void): void;
}

export interface TgMainButton extends TgButton {
  setParams(params: { text?: string; is_active?: boolean; is_visible?: boolean }): void;
  showProgress(leaveActive?: boolean): void;
  hideProgress(): void;
}

export interface TgHaptics {
  impactOccurred(style: 'light' | 'medium' | 'heavy' | 'rigid' | 'soft'): void;
  notificationOccurred(type: 'error' | 'success' | 'warning'): void;
  selectionChanged(): void;
}

export interface TelegramWebApp {
  initData: string;
  initDataUnsafe: { start_param?: string };
  colorScheme: ColorScheme;
  themeParams: ThemeParams;
  safeAreaInset?: Insets;
  contentSafeAreaInset?: Insets;
  BackButton: TgButton;
  MainButton: TgMainButton;
  HapticFeedback?: TgHaptics;
  ready(): void;
  expand(): void;
  disableVerticalSwipes?: () => void;
  enableVerticalSwipes?: () => void;
  onEvent(event: string, fn: () => void): void;
  offEvent(event: string, fn: () => void): void;
}

declare global {
  interface Window {
    Telegram?: { WebApp?: TelegramWebApp };
  }
}

/** The Telegram object, or undefined in a plain browser. */
export function getWebApp(): TelegramWebApp | undefined {
  return window.Telegram?.WebApp;
}
