// The main screens drawn for a Ukrainian member: the catalog texts show, and no English catalog text is left
// (texts the server sends are shown as sent, so every string of the fixtures is taken out before the sweep).
import { render } from 'preact';
import { act } from 'preact/test-utils';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { getMe } from '../api';
import { COPERNICUS } from '../charts/Attribution';
import { anna, button, click, dashboard, detail, heatmap, monthly, mount, unmountAll } from '../care/testing';
import { resetWrites } from '../care/writes';
import { ADMIN, installServer, roomOut, spotOut } from '../editor/testing';
import { Dashboard } from '../screens/dashboard/Dashboard';
import { HeatmapScreen } from '../screens/heatmap/HeatmapScreen';
import { Home } from '../screens/home/Home';
import { OutdoorSpot } from '../screens/outdoor-spot/OutdoorSpot';
import { PlantDetail } from '../screens/plant/PlantDetail';
import { RoomEditor } from '../screens/room-editor/RoomEditor';
import { Rooms } from '../screens/rooms/Rooms';
import { SunChartScreen } from '../screens/sun-chart/SunChartScreen';
import { Timeline } from '../screens/timeline/Timeline';
import { App } from '../shell/App';
import { fakeWebApp, installWebApp } from '../shell/testing';
import { getLanguage, setLanguage } from './index';

const ME_UK = { ...ADMIN, language: 'uk' as const };
const ME_EN = { ...ADMIN, language: 'en' as const };

const strings = (value: unknown, out: Set<string> = new Set()): Set<string> => {
  if (typeof value === 'string') out.add(value);
  else if (Array.isArray(value)) value.forEach((v) => strings(v, out));
  else if (value && typeof value === 'object') Object.values(value).forEach((v) => strings(v, out));
  return out;
};

/** The words in Latin letters that are left once the server's own texts, units and codes are taken out. */
function stray(text: string, served: unknown): string[] {
  let rest = text;
  // codes (soil, water, low) stay: a raw code that falls through a fallback must show up as a stray word
  const texts = [...strings(served)].filter((s) => s.length >= 3 && !/^[a-z0-9_]+$/.test(s)).sort((a, b) => b.length - a.length);
  for (const sent of texts) rest = rest.split(sent).join(' ');
  rest = rest.split(COPERNICUS).join(' ').split('mol/m²/day').join(' ').split('моль/м²/добу').join(' ').replace(/°C/g, ' ');
  return (rest.match(/[A-Za-z]+/g) ?? []).filter((w) => w.length > 1 && w !== 'OK');
}

beforeEach(() => {
  resetWrites();
  installWebApp(fakeWebApp());
  URL.createObjectURL = vi.fn(() => 'blob:photo');
  URL.revokeObjectURL = vi.fn();
  HTMLCanvasElement.prototype.getContext = (() => null) as typeof HTMLCanvasElement.prototype.getContext;
  history.replaceState(null, '', '/app/');
});
afterEach(() => {
  unmountAll();
  vi.unstubAllGlobals();
  setLanguage('en');
});

const ROOMS = {
  rooms: [
    { room_id: 3, name: 'Living room', kind: 'indoor', rotation_deg: 90, revision: 1, plant_count: 2, plants: [] },
    { room_id: 5, name: 'Balcony', kind: 'outdoor', rotation_deg: 270, revision: 1, plant_count: 1, plants: [{ plant_id: 31, nickname: 'Basil', status: 'healthy' }] },
  ],
};
const HOUSEHOLD = {
  plants: { total: 5, healthy: 3, stressed: 1, critical: 1 }, rooms: 2, due_today: 2, must_do_today: 1, attention: 1,
  next_care_day: '2026-12-03', next_care_day_plant_count: 3, missing_facts: 2, location_set: false, report_unseen: true,
};
const PLANTS = { plants: [{ plant: { plant_id: 21, nickname: 'Fern', status: 'healthy' }, species_name: 'Boston fern', room_id: 3, room_name: 'Living room', outdoor: false }] };
const TIMELINE = {
  plant_id: 21, truncated: false,
  items: [
    { type: 'photo', happened_at: '2026-10-02T09:00:00Z', attachment_id: 61, source: 'chat', view_type: 'whole_plant', uploader: anna },
    { type: 'status', happened_at: '2026-10-05T09:00:00Z', old_status: 'healthy', new_status: 'stressed', source: 'diagnosis', reason: 'Yellow leaves', member: null },
    { type: 'care', happened_at: '2026-11-03T09:00:00Z', entry: { record: { kind: 'care', id: 3, recorded_at: '2026-11-03T09:00:00Z', undo_until: null }, kind: 'water', happened_at: '2026-11-03T09:00:00Z', approximate: true, origin: 'app', member: anna, recorded_by: anna, occurrence_id: null, amount_ml: null, strength: null, check_result: null } },
  ],
};

describe('the language comes from /api/me', () => {
  it('switches the Mini App to Ukrainian when /api/me says so, and back to English', async () => {
    installServer({ 'GET /api/me': { body: ME_UK } });
    await getMe();
    expect(getLanguage()).toBe('uk');
    installServer({ 'GET /api/me': { body: ME_EN } });
    await getMe();
    expect(getLanguage()).toBe('en');
    installServer({ 'GET /api/me': { body: ADMIN } }); // an answer without a language is English
    setLanguage('uk');
    await getMe();
    expect(getLanguage()).toBe('en');
  });
});

describe('the whole app redraws when /api/me says Ukrainian', () => {
  it('shows a screen that never asks for /api/me (Rooms) in Ukrainian once the language arrives', async () => {
    history.replaceState(null, '', '/app/rooms');
    installServer({ 'GET /api/me': { body: ME_UK }, 'GET /api/rooms': { body: ROOMS } });
    const page = await mount(<App />);
    expect(page.textContent).toContain('Room');
    expect(page.textContent).toContain('Rooms');
    await act(() => getMe().then(() => undefined));
    await act(() => new Promise((resolve) => setTimeout(resolve, 0)));
    expect(page.textContent).toContain('Кімнати');
    expect(page.textContent).toContain('2 рослини · стіна A дивиться на Сх 90°');
    expect(document.documentElement.lang).toBe('uk');
  });
});

describe('the main screens in Ukrainian', () => {
  beforeEach(() => setLanguage('uk')); // main.tsx does this from /api/me before the first screen
  const home = { 'GET /api/me': { body: ME_UK }, 'GET /api/household': { body: HOUSEHOLD } };
  const plantPage = { 'GET /api/me': { body: ME_UK }, 'GET /api/plants/21': { body: detail({ alerts: [{ nudge_id: 4, kind: 'frost', plant: null, acknowledged_by: null, acknowledged_at: null, created_at: '2026-12-01T05:00:00Z' }] as never }) }, 'GET /api/photos/55/thumbnail': { body: {} } };
  const dash = { 'GET /api/me': { body: ME_UK }, 'GET /api/dashboard': { body: dashboard({ alerts: [{ nudge_id: 4, kind: 'frost', plant: null, acknowledged_by: anna, acknowledged_at: '2026-12-01T05:00:00Z', created_at: '2026-12-01T04:00:00Z' }] as never }) }, 'GET /api/rooms': { body: ROOMS } };

  it('Home: figures, status in words, notes and links', async () => {
    installServer(home);
    const page = await mount(<Home />);
    const text = page.textContent ?? '';
    expect(text).toContain('Привіт · Ada');
    expect(text).toContain('Адміністратор');
    expect(text).toContain('здорових: 3, у стресі: 1, у критичному стані: 1');
    expect(text).toContain('3 рослини');
    expect(text).toContain('Для 2 рослин ще є факти, які можна додати.');
    expect(text).toContain('Новий місячний звіт готовий.');
    expect(stray(text, home)).toEqual([]);
  });

  it('Dashboard: due task, claim and snooze buttons, weather, strip and alerts', async () => {
    installServer(dash);
    const page = await mount(<Dashboard />);
    const text = page.textContent ?? '';
    for (const word of ['Сьогодні', 'Потрібно зараз', 'Незабаром', 'Очікуються заморозки', 'Підтверджено: Anna', 'Поллю я', 'Відкласти до', 'Хмарно, від 1 до 6 °C', 'Прогноз', 'без догляду', 'Орієнтовно', 'Прострочений догляд']) expect(text, word).toContain(word);
    expect(stray(text, dash)).toEqual([]);
  });

  it('Dashboard: the empty line names the next care day and counts plants in Ukrainian', async () => {
    const server = { 'GET /api/me': { body: ME_UK }, 'GET /api/dashboard': { body: dashboard({ due: [] }) }, 'GET /api/rooms': { body: ROOMS } };
    installServer(server);
    const text = (await mount(<Dashboard />)).textContent ?? '';
    expect(text).toContain('Сьогодні нічого робити. Наступний день догляду: четвер (6 рослин).');
  });

  it('Dashboard: the care notice after Done, undo, already resolved and advice changed', async () => {
    installServer({ ...dash, 'POST /api/occurrences/101/complete': { body: { outcome: 'completed', occurrence_id: 101, record: { kind: 'care', id: 9, recorded_at: new Date().toISOString(), undo_until: new Date(Date.now() + 600_000).toISOString() }, hint: null, resolved_by: null, resolved_at: null, can_water_too: false, advice: null, evidence: [], can_override: false, state: { plant_id: 21, care_state_revision: 5, items: [] } } } });
    const page = await mount(<Dashboard />);
    await click(button(page, 'Watered'));
    const text = page.textContent ?? '';
    expect(text).toContain('Fern: записано — Watered.');
    expect(text).toContain('Скасувати');
    expect(stray(text.replace(/Fern|Watered/g, ''), dash)).toEqual([]);
  });

  it('PlantDetail: facts, advice, history, light, best spot and links', async () => {
    installServer(plantPage);
    const page = await mount(<PlantDetail params={{ id: '21' }} />);
    const text = page.textContent ?? '';
    for (const word of ['Здорова', 'Вид', 'Boston fern (не підтверджено, впевненість 82%)', 'середній, завширшки 14 см, пластик', 'ґрунт', 'Дренаж', 'є', 'Порада зараз', 'Орієнтовно', 'Приблизно 400–650 мл', 'Підживлюйте половинною дозою.', 'Світло: Слабке', 'Ризик опіків', 'Постійні ризики', 'Найкраще місце', 'Історія догляду', 'Полито', 'Фото й хронологія ›', 'Світло протягом року ›', 'Записати догляд', 'Новий приріст']) expect(text, word).toContain(word);
    expect(stray(text, plantPage)).toEqual([]);
  });

  it('PlantDetail: each care entry, reading and approximate time reads in Ukrainian', async () => {
    const server = { ...plantPage, 'GET /api/plants/21': { body: detail({ recent_readings: [{ record: { kind: 'reading', id: 5, recorded_at: '2026-11-29T08:00:00Z', undo_until: null }, check_kind: 'finger_depth', level: 'still_moist', meaning: 'not_ready', happened_at: '2026-11-29T08:00:00Z', member: anna, recorded_by: anna } as never] }) } };
    installServer(server);
    const text = (await mount(<PlantDetail params={{ id: '21' }} />)).textContent ?? '';
    expect(text).toContain('Показання: ще вологий (ще не готова) · Anna');
    expect(stray(text, server)).toEqual([]);
  });

  it('Rooms: counts, compass directions and the outdoor list', async () => {
    const server = { 'GET /api/me': { body: ME_UK }, 'GET /api/rooms': { body: ROOMS } };
    installServer(server);
    const page = await mount(<Rooms />);
    const text = page.textContent ?? '';
    expect(text).toContain('2 рослини · стіна A дивиться на Сх 90°');
    expect(text).toContain('Balcony · дивиться на Зх 270°');
    expect(text).toContain('Рослини надворі');
    expect(stray(text, server)).toEqual([]);
  });

  it('RoomEditor: the plan, the lists, the room sheet and the window sheet', async () => {
    const server = { 'GET /api/me': { body: ME_UK }, 'GET /api/rooms/3': { body: roomOut() } };
    installServer(server);
    const host = document.createElement('div');
    document.body.append(host);
    await act(() => render(<RoomEditor params={{ id: '3' }} />, host));
    await act(() => new Promise((resolve) => setTimeout(resolve, 0)));
    await act(() => new Promise((resolve) => setTimeout(resolve, 0)));
    const text = host.textContent ?? '';
    for (const word of ['Адміністратор', 'Додати вікно', 'Кімната…', 'Зберегти', 'Вікно (1)', 'Рослини (2 рослини)', 'Карта світла', 'Стіна A дивиться на Пн 0°', 'Усі кімнати']) expect(text, word).toContain(word);
    expect(host.querySelector('svg.canvas')?.getAttribute('aria-label')).toBe('План кімнати, стіна A вгорі');
    await act(() => [...host.querySelectorAll('button')].find((b) => b.textContent === 'Кімната…')?.click());
    const sheet = document.querySelector('.sheet')?.textContent ?? '';
    for (const word of ['Назва', 'Ширина (стіни A і C)', 'Відбивна здатність стін', 'Світлі']) expect(sheet, word).toContain(word);
    expect(stray(text + ' ' + sheet, server)).toEqual([]);
    await act(() => render(null, host));
    host.remove();
  });

  it('OutdoorSpot: the form with the eight compass buttons', async () => {
    const server = { 'GET /api/me': { body: ME_UK }, 'GET /api/plants/31/outdoor': { body: spotOut() } };
    installServer(server);
    const host = document.createElement('div');
    document.body.append(host);
    await act(() => render(<OutdoorSpot params={{ id: '31' }} />, host));
    await act(() => new Promise((resolve) => setTimeout(resolve, 0)));
    await act(() => new Promise((resolve) => setTimeout(resolve, 0)));
    const text = host.textContent ?? '';
    for (const word of ['Місце надворі', 'Куди воно дивиться', 'ПнСх', 'ПдЗх', 'Плита або балкон угорі', 'Перила', 'Скляні', 'Зберегти']) expect(text, word).toContain(word);
    expect(stray(text, server)).toEqual([]);
    await act(() => render(null, host));
    host.remove();
  });

  it('SunChartScreen: titles, chips, level and direct sun lines, thresholds and notes', async () => {
    const server = { 'GET /api/me': { body: ME_UK }, 'GET /api/plants/21/light/monthly': { body: monthly() } };
    installServer(server);
    const text = (await mount(<SunChartScreen params={{ id: '21' }} />)).textContent ?? '';
    for (const word of ['Світло протягом року', 'Добове світло на горизонтальній площині', 'Мінімум для доброго росту 6', 'Мінімум для виживання 2,5', '▲ зараз', 'груд.', 'Пороги для типу «помірне світло»: виживання 2,5, добрий ріст 6 моль/м²/добу.', 'Пряме сонце', 'Назад до рослини']) expect(text, word).toContain(word);
    expect(stray(text, server)).toEqual([]);
  });

  it('HeatmapScreen: controls, legend key, spot sentences with the picked plant', async () => {
    history.replaceState(null, '', '/app/rooms/3/heatmap?plant=21');
    const server = { 'GET /api/me': { body: ME_UK }, 'GET /api/rooms/3': { body: roomOut() }, 'GET /api/plants': { body: PLANTS }, 'GET /api/rooms/3/heatmap?plant_id=21': { body: heatmap({ selected_plant_id: 21, selection: 'ranked' as never }) } };
    installServer(server);
    const page = await mount(<HeatmapScreen params={{ id: '3' }} />);
    const text = page.textContent ?? '';
    for (const word of ['Карта світла: Living room', 'Знайти місце для', 'Місяць: грудень', 'Квадрат — на підвіконні', 'Модельні оцінки', 'Усі місця словами: 2', 'На підвіконні вікна на стіні B · Сх 90°', 'прямого сонця 3 год']) expect(text, word).toContain(word);
    expect(page.querySelector('.legend')?.getAttribute('aria-label')).toBe('Легенда');
    expect(stray(text, server)).toEqual([]);
  });

  it('Timeline: status changes, approximate care and the compare hint', async () => {
    const server = { 'GET /api/me': { body: ME_UK }, 'GET /api/plants/21/timeline': { body: TIMELINE }, 'GET /api/photos/61/thumbnail': { body: {} } };
    installServer(server);
    const text = (await mount(<Timeline params={{ id: '21' }} />)).textContent ?? '';
    for (const word of ['Хронологія', 'Стан змінено: Здорова → У стресі: Yellow leaves', 'Полито приблизно', '(за повідомленням)', 'Що відбувалося', 'Фото']) expect(text, word).toContain(word);
    expect(stray(text, server)).toEqual([]);
  });

  it('ErrorState and the care refusals read in Ukrainian', async () => {
    const { ApiError, MESSAGES } = await import('../api/client');
    const { careError } = await import('../care/hooks');
    setLanguage('uk');
    expect(MESSAGES.expired).toBe('Сеанс завершився. Закрийте застосунок і відкрийте його знову з чату.');
    expect(careError(new ApiError('refused', 'undo_expired', 409))).toBe('Занадто пізно скасовувати: минуло десять хвилин.');
    expect(careError(new ApiError('refused', 'something_new', 409))).toBe('something_new');
  });
});
