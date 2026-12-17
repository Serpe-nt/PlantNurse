import type { JSX } from 'preact';
import { compassText, roundMm, roundRotation, wallLabel, wallLength, WALLS, type Wall } from '../geometry/frame';
import { fmtNum, t } from '../i18n';
import { NumberField } from '../ui/NumberField';
import { Sheet } from '../ui/Sheet';
import { Choice } from './Choice';
import { CompassDial } from './CompassDial';
import type { PlantDraft, RoomDraft, WindowDraft } from './model';
import { glazing, heights, obstruction, reflectance, yesNo } from './presets';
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

/** At most max characters, counted in code points as the server counts them (an emoji is one). */
export const clipChars = (text: string, max: number): string => {
  const chars = Array.from(text);
  return chars.length > max ? chars.slice(0, max).join('') : text;
};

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
    <Sheet open title={t('sh.roomTitle')} onClose={onClose}>
      <div class="sheet-body">
        <label class="field">
          <span class="field-label">{t('sh.name')}</span>
          <input
            class="field-input text"
            type="text"
            value={room.name}
            onInput={(event) => {
              const name = clipChars(event.currentTarget.value, 40);
              event.currentTarget.value = name; // maxLength would count UTF-16 units, not characters
              edit({ name }, 'room:name');
            }}
          />
        </label>
        <NumberField label={t('sh.width')} unit={t('unit.m')} step={0.05} min={0.5} value={room.width_m} onChange={(v) => set(v, (n) => edit({ width_m: n }, 'room:width'))} />
        <NumberField label={t('sh.depth')} unit={t('unit.m')} step={0.05} min={0.5} value={room.depth_m} onChange={(v) => set(v, (n) => edit({ depth_m: n }, 'room:depth'))} />
        <NumberField label={t('sh.ceiling')} unit={t('unit.m')} step={0.05} min={1} value={room.height_m} onChange={(v) => set(v, (n) => edit({ height_m: n }, 'room:height'))} />
        <div class="rotation">
          <CompassDial rotation={room.rotation_deg} onChange={(r) => edit({ rotation_deg: r }, 'room:rotation')} />
          <div class="rotation-fields">
            <NumberField
              label={t('sh.rotation')}
              unit="°"
              step={1}
              min={0}
              max={359}
              value={room.rotation_deg}
              onChange={(v) => v !== null && edit({ rotation_deg: roundRotation(v) }, 'room:rotation')}
            />
            <p class="hint">{t('ed.wallAFaces', { compass: compassText(room.rotation_deg) })}.</p>
          </div>
        </div>
        <Choice label={t('sh.reflectance')} value={room.wall_reflectance} options={reflectance()} onChange={(v) => edit({ wall_reflectance: v }, 'room:reflectance')} />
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
    <Sheet open title={t('sh.windowTitle', { label: wallLabel(room.rotation_deg, win.wall) })} onClose={onClose}>
      <div class="sheet-body">
        <Choice
          label={t('sh.wall')}
          value={win.wall}
          options={WALLS.map((wall) => ({ value: wall, label: wallLabel(room.rotation_deg, wall) }))}
          onChange={moveTo}
        />
        <NumberField label={t('sh.offset')} unit={t('unit.m')} step={0.05} min={0} value={win.offset_m} onChange={(v) => set(v, (n) => edit({ offset_m: n }, 'offset'))} />
        <p class="hint">{t(win.wall === 'A' || win.wall === 'C' ? 'sh.fromLeft' : 'sh.fromBottom')}</p>
        <NumberField label={t('sh.winWidth')} unit={t('unit.m')} step={0.05} min={0.1} value={win.width_m} onChange={(v) => set(v, (n) => edit({ width_m: n }, 'width'))} />
        <NumberField label={t('sh.winHeight')} unit={t('unit.m')} step={0.05} min={0.1} value={win.height_m} onChange={(v) => set(v, (n) => edit({ height_m: n }, 'height'))} />
        <NumberField label={t('sh.sill')} unit={t('unit.m')} step={0.05} min={0} value={win.sill_m} onChange={(v) => set(v, (n) => edit({ sill_m: n }, 'sill'))} />
        <NumberField label={t('sh.reveal')} unit={t('unit.m')} step={0.05} min={0} max={1} value={win.reveal_depth_m} onChange={(v) => set(v, (n) => edit({ reveal_depth_m: n }, 'reveal'))} />
        <Choice label={t('sh.glazing')} value={win.glazing} options={glazing()} onChange={(glazing) => edit({ glazing }, 'glazing')} />
        <NumberField
          label={t('sh.glazedShare')}
          step={0.05}
          min={0.05}
          max={1}
          value={win.glazed_fraction}
          onChange={(v) => v !== null && v > 0 && v <= 1 && edit({ glazed_fraction: v }, 'glazed')}
        />
        <Choice label={t('sh.airing')} value={win.opens_for_airing ? 'yes' : 'no'} options={yesNo()} onChange={(v) => edit({ opens_for_airing: v === 'yes' }, 'airing')} />
        <Choice
          label={t('sh.obstruction')}
          value={win.obstruction.preset}
          options={obstruction()}
          onChange={(preset) => edit({ obstruction: { ...win.obstruction, preset } }, 'obstruction')}
        />
        {win.obstruction.preset === null && <p class="hint">{t('sh.customHorizon')}</p>}
        <Choice
          label={t('sh.overhang')}
          value={win.overhang ? 'yes' : 'no'}
          options={yesNo()}
          onChange={(v) =>
            edit({ overhang: v === 'yes' ? { depth_m: 0.5, height_m: Math.min(room.height_m, roundMm(win.sill_m + win.height_m + 0.1)) } : null }, 'overhang')
          }
        />
        {win.overhang && (
          <>
            <NumberField label={t('sh.overhangDepth')} unit={t('unit.m')} step={0.05} min={0.05} value={win.overhang.depth_m} onChange={(v) => set(v, (n) => win.overhang && edit({ overhang: { ...win.overhang, depth_m: n } }, 'overhang-depth'))} />
            <NumberField label={t('sh.overhangHeight')} unit={t('unit.m')} step={0.05} min={0.05} value={win.overhang.height_m} onChange={(v) => set(v, (n) => win.overhang && edit({ overhang: { ...win.overhang, height_m: n } }, 'overhang-height'))} />
          </>
        )}
        {error && (
          <p class="error" role="alert">
            {error}
          </p>
        )}
        <button type="button" class="button danger" onClick={onDelete}>
          {t('sh.removeWindow')}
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
        ? t(plant.height_is_estimate ? 'sh.savedHeightEst' : 'sh.savedHeight', { n: fmtNum(savedHeight) })
        : t('sh.fromPreset');
  return (
    <Sheet open title={plant.nickname} onClose={onClose}>
      <div class="sheet-body">
        {!placed && (
          <>
            <p class="hint">{t('sh.plantUnplaced')}</p>
            <button type="button" class="button" onClick={() => edit({ x_m: roundMm(room.width_m / 2), y_m: roundMm(room.depth_m / 2) }, 'place')}>
              {t('sh.putMiddle')}
            </button>
          </>
        )}
        <NumberField label={t('sh.posX')} unit={t('unit.m')} step={0.05} min={0} max={room.width_m} value={plant.x_m} onChange={(v) => set(v, (n) => edit({ x_m: n }, 'x'))} />
        <NumberField label={t('sh.posY')} unit={t('unit.m')} step={0.05} min={0} max={room.depth_m} value={plant.y_m} onChange={(v) => set(v, (n) => edit({ y_m: n }, 'y'))} />
        <Choice
          label={t('sh.canopyHeight')}
          value={plant.height_preset as HeightPreset}
          options={heights()}
          onChange={(height_preset) => edit({ height_preset, height_is_estimate: false }, 'preset')}
        />
        {plant.height_preset === 'exact' ? (
          <NumberField label={t('sh.exactHeight')} unit={t('unit.m')} step={0.05} min={0.05} max={room.height_m} value={plant.canopy_height_m} onChange={(v) => set(v, (n) => edit({ canopy_height_m: n, height_is_estimate: false }, 'height'))} />
        ) : (
          <p class="hint">{heightText}</p>
        )}
        {plant.height_preset === 'exact' && plant.height_is_estimate && <p class="hint">{t('sh.aboutEst', { n: fmtNum(plant.canopy_height_m) })}</p>}
        <NumberField label={t('sh.canopyWidth')} unit={t('unit.m')} step={0.05} min={0.05} value={plant.canopy_width_m} onChange={(v) => set(v, (n) => edit({ canopy_width_m: n, width_is_estimate: false }, 'width'))} />
        {plant.width_is_estimate && <p class="hint">{t('sh.aboutEst', { n: fmtNum(plant.canopy_width_m ?? 0.3) })}</p>}
        <p class="hint">{t('sh.samePlace')}</p>
      </div>
    </Sheet>
  );
}
