import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { routeForStartParam, matchRoute } from './paths';
import { currentPath, navigate, startRouter } from './router';
import { fakeWebApp, installWebApp } from './testing';

describe('start_param', () => {
  it.each([
    ['room_12', '/rooms/12'],
    ['plant_5', '/plants/5'],
    ['room_0', null],
    ['plant_-1', null],
    ['plant_1x', null],
    ['room_007', null],
    ['room_', null],
    ['other_3', null],
    ['', null],
    [undefined, null],
  ])('%s maps to %s', (param, expected) => {
    expect(routeForStartParam(param)).toBe(expected);
  });
});

describe('matching', () => {
  const component = (() => null) as never;
  const list = [
    { path: '/', component },
    { path: '/rooms/:id', component },
  ];
  it('matches patterns and captures parameters', () => {
    expect(matchRoute(list, '/')?.route.path).toBe('/');
    expect(matchRoute(list, '/rooms/12')?.params).toEqual({ id: '12' });
    expect(matchRoute(list, '/rooms')).toBeNull();
    expect(matchRoute(list, '/rooms/1/2')).toBeNull();
  });
});

describe('router', () => {
  let stop: () => void = () => undefined;
  beforeEach(() => {
    history.replaceState(null, '', '/app/');
    window.scrollTo = vi.fn(); // jsdom does not implement it
  });
  afterEach(() => {
    stop();
    installWebApp(undefined);
  });

  it('ignores Telegram launch parameters in the query and the fragment', () => {
    history.replaceState(
      null,
      '',
      '/app/rooms/3?tgWebAppStartParam=plant_9&tgWebAppVersion=9.1#tgWebAppData=query_id%3DAA%26hash%3Dabc&tgWebAppPlatform=ios',
    );
    expect(currentPath()).toBe('/rooms/3');
    history.replaceState(null, '', '/app/#tgWebAppData=x&tgWebAppThemeParams=y');
    expect(currentPath()).toBe('/');
    expect(currentPath({ pathname: '/app' })).toBe('/');
    expect(currentPath({ pathname: '/app/plants/4/' })).toBe('/plants/4');
  });

  it('navigating drops the launch parameters from the address', () => {
    history.replaceState(null, '', '/app/?tgWebAppData=x#tgWebAppData=y');
    stop = startRouter(undefined);
    navigate('/rooms/2');
    expect(location.pathname).toBe('/app/rooms/2');
    expect(location.search).toBe('');
    expect(location.hash).toBe('');
  });

  it('opens a start_param deep link on top of Home, so Back returns to Home', () => {
    const tg = fakeWebApp({ initDataUnsafe: { start_param: 'room_12' } });
    installWebApp(tg);
    stop = startRouter(tg);
    expect(currentPath()).toBe('/rooms/12');
    expect(tg.BackButton.show).toHaveBeenCalled();
    history.back();
  });

  it('does not override a path opened directly by a web_app button', () => {
    history.replaceState(null, '', '/app/plants/5');
    const tg = fakeWebApp({ initDataUnsafe: { start_param: 'room_12' } });
    stop = startRouter(tg);
    expect(currentPath()).toBe('/plants/5');
    expect(tg.BackButton.hide).toHaveBeenCalled();
  });

  it('a start_param that is not valid opens Home', () => {
    const tg = fakeWebApp({ initDataUnsafe: { start_param: 'plant_x' } });
    stop = startRouter(tg);
    expect(currentPath()).toBe('/');
  });

  it('the BackButton goes back one step and hides at the start', () => {
    const tg = fakeWebApp();
    stop = startRouter(tg);
    expect(tg.BackButton.hide).toHaveBeenCalled();
    navigate('/rooms/1');
    expect(tg.BackButton.show).toHaveBeenCalled();
    const back = vi.spyOn(history, 'back').mockImplementation(() => undefined);
    vi.mocked(tg.BackButton.onClick).mock.calls[0]![0]();
    expect(back).toHaveBeenCalledOnce();
    back.mockRestore();
  });
});
