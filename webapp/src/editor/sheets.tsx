import type { JSX } from 'preact';
import { compassText, mod360, roundMm, wallLabel, wallLength, WALLS, type Wall } from '../geometry/frame';
import { NumberField } from '../ui/NumberField';
import { Sheet } from '../ui/Sheet';
import { Choice } from './Choice';
import { CompassDial } from './CompassDial';
import type { PlantDraft, RoomDraft, WindowDraft } from './model';
import { GLAZING, HEIGHTS, OBSTRUCTION, REFLECTANCE, YES_NO } from './presets';
import type { HeightPreset } from './types';

export type Change = (next: RoomDraft, tag?: string) => void;

export const patchWindow = (room: RoomDraft, key: string, patch: Partial<WindowDraft>): RoomDraft => ({
  ...room,
  windows: room.windows.map((w) => (w.key === key ? { ...w, ...patch } : w)),
});

export const patchPlant = (room: RoomDraft, id: number, patch: Partial<PlantDraft>): RoomDraft => ({
  ...room,
  plants: room.plants.map((p) => (p.plant_id === id ? { ...p, ...patch } : p)),
});

const set = (value: number | null, apply: (n: number) => void): void => {
  if (value !== null) apply(roundMm(value));
};

interface RoomSheetProps {
  room: RoomDraft;
  onChange: Change;
  onClose: () => void;
}

export function RoomSheet({ room, onChange, onClose }: RoomSheetProps): JSX.Element {
  const edit = (patch: Partial<RoomDraft>, tag: string): void => onChange({ ...room, ...patch }, tag);
  return (
    <Sheet open title="Room" onClose={onClose}>
      <div class="sheet-body">
        <label class="field">
          <span class="field-label">Name</span>
          <input
            class="field-input text"
            type="text"
            maxLength={40}
            value={room.name}
            onInput={(event) => edit({ name: event.currentTarget.value }, 'room:name')}
          />
        </label>
        <NumberField label="Width (wall A and C)" unit="m" step={0.05} min={0.5} value={room.width_m} onChange={(v) => set(v, (n) => edit({ width_m: n }, 'room:width'))} />
        <NumberField label="Depth (wall B and D)" unit="m" step={0.05} min={0.5} value={room.depth_m} onChange={(v) => set(v, (n) => edit({ depth_m: n }, 'room:depth'))} />
        <NumberField label="Ceiling height" unit="m" step={0.05} min={1} value={room.height_m} onChange={(v) => set(v, (n) => edit({ height_m: n }, 'room:height'))} />
        <div class="rotation">
          <CompassDial rotation={room.rotation_deg} onChange={(r) => edit({ rotation_deg: r }, 'room:rotation')} />
          <div class="rotation-fields">
            <NumberField
              label="Wall A faces (degrees from north)"
              unit="°"
              step={1}
              min={0}
              max={359}
              value={room.rotation_deg}
              onChange={(v) => v !== null && edit({ rotation_deg: mod360(v) }, 'room:rotation')}
            />
            <p class="hint">Wall A faces {compassText(room.rotation_deg)}.</p>
          </div>
        </div>
        <Choice label="Wall reflectance" value={room.wall_reflectance} options={REFLECTANCE} onChange={(v) => edit({ wall_reflectance: v }, 'room:reflectance')} />
      </div>
    </Sheet>
  );
}

interface WindowSheetProps {
  room: RoomDraft;
  win: WindowDraft;
  error: string | null;
  onChange: Change;
  onDelete: () => void;
  onClose: () => void;
}

export function WindowSheet({ room, win, error, onChange, onDelete, onClose }: WindowSheetProps): JSX.Element {
  const edit = (patch: Partial<WindowDraft>, field: string): void => onChange(patchWindow(room, win.key, patch), `window:${win.key}:${field}`);
  const moveTo = (wall: Wall): void => {
    const offset = Math.max(0, Math.min(win.offset_m, wallLength(room, wall) - win.width_m));
    edit({ wall, offset_m: roundMm(offset) }, 'wall');
  };
  return (
    <Sheet open title={`Window on wall ${wallLabel(room.rotation_deg, win.wall)}`} onClose={onClose}>
      <div class="sheet-body">
        <Choice
          label="Wall"
          value={win.wall}
          options={WALLS.map((wall) => ({ value: wall, label: wallLabel(room.rotation_deg, wall) }))}
          onChange={moveTo}
        />
        <NumberField label="Offset from the wall's start corner" unit="m" step={0.05} min={0} value={win.offset_m} onChange={(v) => set(v, (n) => edit({ offset_m: n }, 'offset'))} />
        <p class="hint">{win.wall === 'A' || win.wall === 'C' ? 'Measured from the left corner.' : 'Measured from the bottom corner.'}</p>
        <NumberField label="Width" unit="m" step={0.05} min={0.1} value={win.width_m} onChange={(v) => set(v, (n) => edit({ width_m: n }, 'width'))} />
        <NumberField label="Height" unit="m" step={0.05} min={0.1} value={win.height_m} onChange={(v) => set(v, (n) => edit({ height_m: n }, 'height'))} />
        <NumberField label="Sill height" unit="m" step={0.05} min={0} value={win.sill_m} onChange={(v) => set(v, (n) => edit({ sill_m: n }, 'sill'))} />
        <NumberField label="Reveal depth (wall thickness)" unit="m" step={0.05} min={0} max={1} value={win.reveal_depth_m} onChange={(v) => set(v, (n) => edit({ reveal_depth_m: n }, 'reveal'))} />
        <Choice label="Glazing (light let through)" value={win.glazing} options={GLAZING} onChange={(glazing) => edit({ glazing }, 'glazing')} />
        <NumberField
          label="Glass share of the opening (default 0.75)"
          step={0.05}
          min={0.05}
          max={1}
          value={win.glazed_fraction}
          onChange={(v) => v !== null && v > 0 && v <= 1 && edit({ glazed_fraction: v }, 'glazed')}
        />
        <Choice label="Opens for airing" value={win.opens_for_airing ? 'yes' : 'no'} options={YES_NO} onChange={(v) => edit({ opens_for_airing: v === 'yes' }, 'airing')} />
        <Choice
          label="What blocks the sky outside"
          value={win.obstruction.preset}
          options={OBSTRUCTION}
          onChange={(preset) => edit({ obstruction: { ...win.obstruction, preset } }, 'obstruction')}
        />
        {win.obstruction.preset === null && <p class="hint">A custom horizon is kept as it is. Choose a preset to replace it.</p>}
        <Choice
          label="Overhang above the window"
          value={win.overhang ? 'yes' : 'no'}
          options={YES_NO}
          onChange={(v) =>
            edit({ overhang: v === 'yes' ? { depth_m: 0.5, height_m: Math.min(room.height_m, roundMm(win.sill_m + win.height_m + 0.1)) } : null }, 'overhang')
          }
        />
        {win.overhang && (
          <>
            <NumberField label="Overhang depth outward" unit="m" step={0.05} min={0.05} value={win.overhang.depth_m} onChange={(v) => set(v, (n) => win.overhang && edit({ overhang: { ...win.overhang, depth_m: n } }, 'overhang-depth'))} />
            <NumberField label="Overhang height above the floor" unit="m" step={0.05} min={0.05} value={win.overhang.height_m} onChange={(v) => set(v, (n) => win.overhang && edit({ overhang: { ...win.overhang, height_m: n } }, 'overhang-height'))} />
          </>
        )}
        {error && (
          <p class="error" role="alert">
            {error}
          </p>
        )}
        <button type="button" class="button danger" onClick={onDelete}>
          Remove this window
        </button>
      </div>
    </Sheet>
  );
}

interface PlantSheetProps {
  room: RoomDraft;
  plant: PlantDraft;
  /** The height the server shows for the preset the plant has now, when it still has that preset. */
  savedHeight: number | null;
  onChange: Change;
  onClose: () => void;
}

export function PlantSheet({ room, plant, savedHeight, onChange, onClose }: PlantSheetProps): JSX.Element {
  const edit = (patch: Partial<PlantDraft>, field: string): void => onChange(patchPlant(room, plant.plant_id, patch), `plant:${plant.plant_id}:${field}`);
  const placed = plant.x_m !== null && plant.y_m !== null;
  const heightText =
    plant.height_preset === 'exact'
      ? null
      : savedHeight !== null
        ? `${savedHeight} m${plant.height_is_estimate ? ', estimated' : ''}`
        : 'set from the preset when you save';
  return (
    <Sheet open title={plant.nickname} onClose={onClose}>
      <div class="sheet-body">
        {!placed && (
          <>
            <p class="hint">This plant is in the room but its place on the floor is not known.</p>
            <button type="button" class="button" onClick={() => edit({ x_m: roundMm(room.width_m / 2), y_m: roundMm(room.depth_m / 2) }, 'place')}>
              Put it in the middle
            </button>
          </>
        )}
        <NumberField label="Position x (along wall A)" unit="m" step={0.05} min={0} max={room.width_m} value={plant.x_m} onChange={(v) => set(v, (n) => edit({ x_m: n }, 'x'))} />
        <NumberField label="Position y (from wall C)" unit="m" step={0.05} min={0} max={room.depth_m} value={plant.y_m} onChange={(v) => set(v, (n) => edit({ y_m: n }, 'y'))} />
        <Choice
          label="Canopy height"
          value={plant.height_preset as HeightPreset}
          options={HEIGHTS}
          onChange={(height_preset) => edit({ height_preset, height_is_estimate: false }, 'preset')}
        />
        {plant.height_preset === 'exact' ? (
          <NumberField label="Exact canopy height" unit="m" step={0.05} min={0.05} max={room.height_m} value={plant.canopy_height_m} onChange={(v) => set(v, (n) => edit({ canopy_height_m: n, height_is_estimate: false }, 'height'))} />
        ) : (
          <p class="hint">{heightText}</p>
        )}
        {plant.height_preset === 'exact' && plant.height_is_estimate && <p class="hint">about {plant.canopy_height_m} m, estimated</p>}
        <NumberField label="Canopy width" unit="m" step={0.05} min={0.05} value={plant.canopy_width_m} onChange={(v) => set(v, (n) => edit({ canopy_width_m: n, width_is_estimate: false }, 'width'))} />
        {plant.width_is_estimate && <p class="hint">about {plant.canopy_width_m ?? 0.3} m, estimated</p>}
        <p class="hint">Two plants may stand on the same spot at different heights.</p>
      </div>
    </Sheet>
  );
}
