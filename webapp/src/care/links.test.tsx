import { describe, expect, it } from 'vitest';
import { hasRoute, routes } from '../routes';
import { matchRoute, routeForStartParam } from '../shell/paths';

describe('the screens are registered and deep links reach them', () => {
  it('registers the five screens by their route files', () => {
    for (const path of ['/dashboard', '/plants/:id', '/plants/:id/light', '/plants/:id/timeline', '/rooms/:id/heatmap']) {
      expect(hasRoute(path)).toBe(true);
    }
  });

  it('opens plant_<id> on the plant screen', () => {
    const target = routeForStartParam('plant_42');
    expect(target).toBe('/plants/42');
    expect(matchRoute(routes, target ?? '')?.route.path).toBe('/plants/:id');
    expect(matchRoute(routes, '/plants/42')?.params).toEqual({ id: '42' });
  });

  it('opens room_<id> on the room screen (the editor); the light map is /rooms/<id>/heatmap beside it', () => {
    const target = routeForStartParam('room_7');
    expect(matchRoute(routes, target ?? '')?.route.path).toBe('/rooms/:id');
    expect(matchRoute(routes, '/rooms/7/heatmap')?.route.path).toBe('/rooms/:id/heatmap');
  });
});
