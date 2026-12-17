import { locale } from '../i18n';

// Commas dropped, as in care/time.ts, so a day reads the same on every screen.
const plain = (text: string): string => text.replace(/,/g, '');

/** A household-local date (YYYY-MM-DD) as text, e.g. "Wed 2 Dec" (en-GB or uk-UA, i18n.md section 6.3). UTC avoids a day shift in any zone. */
export function formatDay(day: string): string {
  const [year, month, date] = day.split('-').map(Number);
  if (!year || !month || !date) return day;
  return plain(
    new Intl.DateTimeFormat(locale(), { weekday: 'short', day: 'numeric', month: 'short', timeZone: 'UTC' }).format(new Date(Date.UTC(year, month - 1, date))),
  );
}

/** The household-local day of an instant (ISO, ending in Z), formatted like formatDay; without a zone the device zone is used. */
export function formatInstantDay(iso: string, timeZone?: string): string {
  const options: Intl.DateTimeFormatOptions = { weekday: 'short', day: 'numeric', month: 'short' };
  if (timeZone) options.timeZone = timeZone;
  return plain(new Intl.DateTimeFormat(locale(), options).format(new Date(iso)));
}
