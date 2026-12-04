import { HeatmapScreen } from './HeatmapScreen';

// A room deep link (room_<id>) lands on /rooms/<id>, the room screen; this is the light map of that room.
export const route = { path: '/rooms/:id/heatmap', component: HeatmapScreen };
