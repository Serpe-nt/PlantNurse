import { render } from 'preact';
import { getMe } from './api';
import { App } from './shell/App';
import { startRouter } from './shell/router';
import { getWebApp } from './shell/telegram';
import { initTheme } from './shell/theme';
import './ui/ui.css';

const tg = getWebApp();
tg?.ready();
tg?.expand();
initTheme(tg);
startRouter(tg);

// The language comes from /api/me (getMe sets it). Wait for it briefly so the first screen is not drawn in English
// and then redrawn; App redraws by itself when it arrives later or changes.
const settled = getMe().then(
  () => undefined,
  () => undefined,
);
const patience = new Promise<void>((resolve) => setTimeout(resolve, 1500));
void Promise.race([settled, patience]).then(() => render(<App />, document.getElementById('app') as HTMLElement));
