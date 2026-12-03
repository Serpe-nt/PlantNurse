import type { JSX } from 'preact';
import { routes } from '../routes';
import { EmptyState } from '../ui/States';
import { matchRoute } from './paths';
import { useRoutePath } from './router';

export function App(): JSX.Element {
  const match = matchRoute(routes, useRoutePath());
  if (!match) return <EmptyState title="Not available yet" hint="This screen is not part of the app yet." />;
  const Screen = match.route.component;
  return <Screen params={match.params} />;
}
