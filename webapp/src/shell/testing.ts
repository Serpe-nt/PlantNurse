// Test helpers: a stand-in for Telegram.WebApp. Imported by tests only, so it is not in the bundle.
import { vi } from 'vitest';
import type { TelegramWebApp } from './telegram';

type Handler = () => void;

export interface FakeWebApp extends TelegramWebApp {
  emit(event: string): void;
}

export function fakeWebApp(overrides: Partial<TelegramWebApp> = {}): FakeWebApp {
  const handlers = new Map<string, Set<Handler>>();
  const button = () => ({ show: vi.fn(), hide: vi.fn(), onClick: vi.fn(), offClick: vi.fn() });
  const app: FakeWebApp = {
    initData: 'query_id=AA&user=%7B%22id%22%3A1%7D&auth_date=1&hash=abc123',
    initDataUnsafe: {},
    colorScheme: 'light',
    themeParams: { bg_color: '#ffffff', text_color: '#000000' },
    BackButton: button(),
    MainButton: { ...button(), setParams: vi.fn(), showProgress: vi.fn(), hideProgress: vi.fn() },
    ready: vi.fn(),
    expand: vi.fn(),
    onEvent: (event, fn) => void (handlers.get(event) ?? handlers.set(event, new Set()).get(event))?.add(fn),
    offEvent: (event, fn) => void handlers.get(event)?.delete(fn),
    emit: (event) => handlers.get(event)?.forEach((fn) => fn()),
    ...overrides,
  };
  return app;
}

export function installWebApp(app: TelegramWebApp | undefined): void {
  window.Telegram = app ? { WebApp: app } : undefined;
}

export function jsonResponse(status: number, body: unknown, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json', ...headers } });
}
