import { api } from '../api';
import type {
  AlertOut, CareKind, CareOut, CompleteIn, CompleteOut, DashboardOut, GrowthOut, HeatmapOut, HeatmapPendingOut,
  MonthlyLightOut, PlantDetailOut, PlantsOut, PlantStateOut, ReadingOutcomeOut, RecordRef, TimelineOut, UndoOut,
} from './types';

export const getDashboard = (): Promise<DashboardOut> => api<DashboardOut>('/api/dashboard');
export const getPlants = (): Promise<PlantsOut> => api<PlantsOut>('/api/plants');
export const getPlantDetail = (plantId: number): Promise<PlantDetailOut> => api<PlantDetailOut>(`/api/plants/${plantId}`);
export const getMonthlyLight = (plantId: number): Promise<MonthlyLightOut> =>
  api<MonthlyLightOut>(`/api/plants/${plantId}/light/monthly`);
export const getTimeline = (plantId: number): Promise<TimelineOut> => api<TimelineOut>(`/api/plants/${plantId}/timeline`);

/** 200 is the light map; 202 is { state: "preparing" }; 200 can also say not_available. */
export const getHeatmap = (roomId: number, plantId: number | null): Promise<HeatmapOut | HeatmapPendingOut> =>
  api<HeatmapOut | HeatmapPendingOut>(`/api/rooms/${roomId}/heatmap${plantId === null ? '' : `?plant_id=${plantId}`}`);

export const completeOccurrence = (occurrenceId: number, body: CompleteIn): Promise<CompleteOut> =>
  api<CompleteOut>(`/api/occurrences/${occurrenceId}/complete`, { method: 'POST', body });
export const claimOccurrence = (occurrenceId: number): Promise<PlantStateOut> =>
  api<PlantStateOut>(`/api/occurrences/${occurrenceId}/claim`, { method: 'POST' });
export const releaseClaim = (occurrenceId: number): Promise<PlantStateOut> =>
  api<PlantStateOut>(`/api/occurrences/${occurrenceId}/claim`, { method: 'DELETE' });
export const snoozeOccurrence = (occurrenceId: number): Promise<PlantStateOut> =>
  api<PlantStateOut>(`/api/occurrences/${occurrenceId}/snooze`, { method: 'POST' });
export const logCare = (plantId: number, kind: CareKind, operationId: string): Promise<CareOut> =>
  api<CareOut>(`/api/plants/${plantId}/care`, { method: 'POST', body: { kind, operation_id: operationId } });
export const logReading = (plantId: number, checkKind: string, level: string, operationId: string): Promise<ReadingOutcomeOut> =>
  api<ReadingOutcomeOut>(`/api/plants/${plantId}/readings`, {
    method: 'POST',
    body: { check_kind: checkKind, level, operation_id: operationId },
  });
export const logGrowth = (plantId: number, operationId: string): Promise<GrowthOut> =>
  api<GrowthOut>(`/api/plants/${plantId}/growth`, { method: 'POST', body: { note: null, operation_id: operationId } });
export const undoRecord = (record: Pick<RecordRef, 'kind' | 'id'>): Promise<UndoOut> =>
  api<UndoOut>('/api/undo', { method: 'POST', body: { kind: record.kind, id: record.id } });
export const acknowledgeAlert = (nudgeId: number): Promise<AlertOut> =>
  api<AlertOut>(`/api/alerts/${nudgeId}/acknowledge`, { method: 'POST' });
