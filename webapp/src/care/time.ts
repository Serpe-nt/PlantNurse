/** Household-local time of an instant, e.g. "Thu 3 Dec, 07:55". Without a zone the device zone is used. */
export function formatWhen(iso: string, timeZone?: string): string {
  const options: Intl.DateTimeFormatOptions = {
    weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false,
  };
  if (timeZone) options.timeZone = timeZone;
  return new Intl.DateTimeFormat('en-GB', options).format(new Date(iso)).replace(',', '');
}

/** "Thursday" for a household-local date (YYYY-MM-DD). */
export function weekdayName(day: string): string {
  const [year, month, date] = day.split('-').map(Number);
  if (!year || !month || !date) return day;
  return new Intl.DateTimeFormat('en-GB', { weekday: 'long', timeZone: 'UTC' }).format(new Date(Date.UTC(year, month - 1, date)));
}

/** "Mar" for month 1..12. */
export function monthName(month: number, style: 'short' | 'long' = 'short'): string {
  return new Intl.DateTimeFormat('en-GB', { month: style, timeZone: 'UTC' }).format(new Date(Date.UTC(2001, month - 1, 1)));
}
