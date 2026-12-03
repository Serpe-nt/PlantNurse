import { api } from '../api/client';
import type { OutdoorSpotIn, OutdoorSpotOut, PlacementIn, RoomOut, RoomSaveIn, RoomsOut } from './types';

export const getRooms = (): Promise<RoomsOut> => api<RoomsOut>('/api/rooms');
export const getRoom = (roomId: number): Promise<RoomOut> => api<RoomOut>(`/api/rooms/${roomId}`);
export const saveRoom = (roomId: number, body: RoomSaveIn): Promise<RoomOut> =>
  api<RoomOut>(`/api/rooms/${roomId}`, { method: 'PUT', body });
export const savePlacements = (roomId: number, placements: PlacementIn[]): Promise<RoomOut> =>
  api<RoomOut>(`/api/rooms/${roomId}/placements`, { method: 'PUT', body: { placements } });
export const getOutdoorSpot = (plantId: number): Promise<OutdoorSpotOut> =>
  api<OutdoorSpotOut>(`/api/plants/${plantId}/outdoor`);
export const saveOutdoorSpot = (plantId: number, body: OutdoorSpotIn): Promise<OutdoorSpotOut> =>
  api<OutdoorSpotOut>(`/api/plants/${plantId}/outdoor`, { method: 'PUT', body });
