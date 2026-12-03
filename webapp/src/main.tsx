import { render } from 'preact';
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
render(<App />, document.getElementById('app') as HTMLElement);
