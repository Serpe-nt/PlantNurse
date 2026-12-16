import { setLanguage } from '../i18n';
import { api } from './client';
import type { AttributionsOut, HouseholdOut, MeOut } from './types';

/** The member and their language: the Mini App follows the bot setting and has no switch of its own. */
export const getMe = (): Promise<MeOut> =>
  api<MeOut>('/api/me').then((me) => {
    setLanguage(me.language);
    return me;
  });
export const getHousehold = (): Promise<HouseholdOut> => api<HouseholdOut>('/api/household');
export const getAttributions = (): Promise<AttributionsOut> => api<AttributionsOut>('/api/attributions');
