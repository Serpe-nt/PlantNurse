import { api } from './client';
import type { AttributionsOut, HouseholdOut, MeOut } from './types';

export const getMe = (): Promise<MeOut> => api<MeOut>('/api/me');
export const getHousehold = (): Promise<HouseholdOut> => api<HouseholdOut>('/api/household');
export const getAttributions = (): Promise<AttributionsOut> => api<AttributionsOut>('/api/attributions');
