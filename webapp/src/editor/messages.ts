// Plain-language text for validation errors, from the field and reason codes of web-api.md section 7.
import type { FitError } from '../geometry/frame';
import { ApiError } from '../api/client';
import { lookup, t } from '../i18n';

const fieldWords = (code: string): string | undefined => lookup(`field.${code}`);

/** "room.windows.1.offset_m" is "Window 2, offset". */
export function humanField(field: string): string {
  const parts = field.split('.');
  const window = parts[0] === 'room' ? parts.slice(1) : parts;
  const last = fieldWords(window[window.length - 1] ?? '') ?? window[window.length - 1] ?? field;
  if (window[0] === 'windows' && window[1] !== undefined) return t('msg.windowN', { n: Number(window[1]) + 1, field: last });
  if (window[0] === 'placements' && window[1] !== undefined) return t('msg.plantN', { n: Number(window[1]) + 1, field: last });
  return last.charAt(0).toUpperCase() + last.slice(1);
}

export const reasonText = (reason: string): string => lookup(`reason.${reason}`) ?? t('reason._other');

export function fitMessage(error: FitError): string {
  const field = fieldWords(error.field) ?? error.field;
  return t('msg.windowFit', { n: error.index + 1, field, reason: reasonText(error.reason) });
}

/** A 422 body {field, reason} as a sentence; anything else as the client's message. */
export function validationMessage(error: unknown): string | null {
  if (!(error instanceof ApiError) || error.kind !== 'validation') return null;
  const body = error.body as { field?: unknown; reason?: unknown } | null;
  if (typeof body?.field !== 'string' || typeof body.reason !== 'string') return error.message;
  return t('msg.fieldReason', { field: humanField(body.field), reason: reasonText(body.reason) });
}
