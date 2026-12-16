import { dateLocale } from '../i18n';

/** A household-local date (YYYY-MM-DD) as text, e.g. "Wed, 2 Dec" (English follows the device, as before). UTC avoids a day shift in any zone. */
export function formatDay(day: string): string {
  const [year, month, date] = day.split('-').map(Number);
  if (!year || !month || !date) return day;
  return new Intl.DateTimeFormat(dateLocale(), { weekday: 'short', day: 'numeric', month: 'short', timeZone: 'UTC' }).format(
    new Date(Date.UTC(year, month - 1, date)),
  );
}

/** The household-local day of an instant (ISO, ending in Z), formatted like formatDay; without a zone the device zone is used. */
export function formatInstantDay(iso: string, timeZone?: string): string {
  const options: Intl.DateTimeFormatOptions = { weekday: 'short', day: 'numeric', month: 'short' };
  if (timeZone) options.timeZone = timeZone;
  return new Intl.DateTimeFormat(dateLocale(), options).format(new Date(iso));
}
