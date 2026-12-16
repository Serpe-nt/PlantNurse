import type { JSX } from 'preact';
import { routes } from '../routes';
import { useLanguage, t } from '../i18n';
import { EmptyState } from '../ui/States';
import { matchRoute } from './paths';
import { useRoutePath } from './router';

export function App(): JSX.Element {
  useLanguage(); // the whole tree redraws when /api/me says the member's language
  const match = matchRoute(routes, useRoutePath());
  if (!match) return <EmptyState title={t('app.notAvailable')} hint={t('app.notAvailableHint')} />;
  const Screen = match.route.component;
  return <Screen params={match.params} />;
}
