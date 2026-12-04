import type { JSX } from 'preact';
import { useState } from 'preact/hooks';
import { ApiError, ConflictError, describeError } from '../../api/client';
import { getMe, useResource, type MeOut } from '../../api';
import { Choice } from '../../editor/Choice';
import { getOutdoorSpot, saveOutdoorSpot } from '../../editor/api';
import { validationMessage } from '../../editor/messages';
import { RAILINGS, YES_NO, type Option } from '../../editor/presets';
import type { OutdoorSpotIn, OutdoorSpotOut } from '../../editor/types';
import { compassText, mod360, roundMm } from '../../geometry/frame';
import type { RouteProps } from '../../routes';
import { useMainButton } from '../../shell/buttons';
import { haptic } from '../../shell/haptics';
import { Link } from '../../shell/router';
import { NumberField } from '../../ui/NumberField';
import { EmptyState, ErrorState, Loading } from '../../ui/States';
import '../../editor/editor.css';

// Eight buttons: the azimuth of the building wall's outward normal.
const FACINGS: Option<string>[] = [
  ['N', 0],
  ['NE', 45],
  ['E', 90],
  ['SE', 135],
  ['S', 180],
  ['SW', 225],
  ['W', 270],
  ['NW', 315],
].map(([label, azimuth]) => ({ value: String(azimuth), label: String(label) }));

export function OutdoorSpot({ params }: RouteProps): JSX.Element {
  const plantId = Number(params.id);
  const valid = Number.isInteger(plantId) && plantId > 0;
  const me = useResource(getMe);
  const spot = useResource(() => (valid ? getOutdoorSpot(plantId) : Promise.reject(new ApiError('not_found', 'Not found.', 404))), [plantId]);
  if (!valid) return <EmptyState title="No such plant" />;
  const failed = spot.status === 'error' && !spot.data ? spot : me.status === 'error' && !me.data ? me : null;
  return (
    <main>
      <h1>Outdoor spot</h1>
      {failed && <ErrorState error={failed.error} onRetry={failed.reload} />}
      {!failed && !(me.data && spot.data) && <Loading />}
      {me.data && spot.data && <SpotScreen me={me.data} first={spot.data} />}
    </main>
  );
}

function SpotScreen({ me, first }: { me: MeOut; first: OutdoorSpotOut }): JSX.Element {
  const [current, setCurrent] = useState(first);
  const [resets, setResets] = useState(0);
  const [notice, setNotice] = useState<{ error: boolean; text: string } | null>(null);
  return (
    <>
      <h2>{current.room_name}</h2>
      {current.shared_with.length > 0 && (
        <p class="hint">
          Facing, slab and railing apply to the other plants here too: {current.shared_with.map((p) => p.nickname).join(', ')}.
        </p>
      )}
      {notice && (
        <p class={notice.error ? 'error' : 'ok'} role={notice.error ? 'alert' : 'status'}>
          {notice.text}
        </p>
      )}
      {me.is_admin ? (
        <SpotForm
          key={resets}
          spot={current}
          onSaved={(saved) => {
            setCurrent(saved);
            setNotice({ error: false, text: 'Saved.' });
          }}
          onConflict={(latest) => {
            setCurrent(latest);
            setResets((n) => n + 1);
            setNotice({ error: true, text: 'Someone else changed this spot. The current values are shown.' });
          }}
          onError={(text) => setNotice({ error: true, text })}
        />
      ) : (
        <SpotFacts spot={current} />
      )}
      <p>
        <Link href="/rooms" class="back-link">All rooms</Link>
      </p>
    </>
  );
}

const railingLabel = (railing: string): string => RAILINGS.find((r) => r.value === railing)?.label ?? railing;

function SpotFacts({ spot }: { spot: OutdoorSpotOut }): JSX.Element {
  return (
    <dl class="facts">
      <dt>Faces</dt>
      <dd>{compassText(spot.facing_deg)}</dd>
      <dt>Distance from the wall</dt>
      <dd>{spot.distance_m} m</dd>
      <dt>Canopy height</dt>
      <dd>{spot.height_is_estimate ? `about ${spot.canopy_height_m} m, estimated` : `${spot.canopy_height_m} m`}</dd>
      <dt>Slab or balcony above</dt>
      <dd>{spot.slab_above ? `Yes, ${spot.slab_depth_m} m out, ${spot.slab_height_m} m up` : 'No'}</dd>
      <dt>Railing</dt>
      <dd>
        {railingLabel(spot.railing)}
        {spot.railing !== 'none' && `, ${spot.railing_height_m} m high, ${spot.railing_distance_m} m from the wall`}
      </dd>
    </dl>
  );
}

interface FormProps {
  spot: OutdoorSpotOut;
  onSaved: (spot: OutdoorSpotOut) => void;
  onConflict: (spot: OutdoorSpotOut) => void;
  onError: (text: string) => void;
}

const bodyOf = (spot: OutdoorSpotOut): OutdoorSpotIn => ({
  expected_room_revision: spot.room_revision,
  facing_deg: spot.facing_deg,
  distance_m: spot.distance_m,
  canopy_height_m: spot.canopy_height_m,
  slab_above: spot.slab_above,
  slab_height_m: spot.slab_height_m,
  slab_depth_m: spot.slab_depth_m,
  railing: spot.railing,
  railing_height_m: spot.railing_height_m,
  railing_distance_m: spot.railing_distance_m,
});

function SpotForm({ spot, onSaved, onConflict, onError }: FormProps): JSX.Element {
  const [form, setForm] = useState(() => bodyOf(spot));
  const [busy, setBusy] = useState(false);
  const dirty = JSON.stringify(form) !== JSON.stringify(bodyOf(spot));
  const edit = (patch: Partial<OutdoorSpotIn>): void => setForm((f) => ({ ...f, ...patch }));
  const num = (key: keyof OutdoorSpotIn) => (value: number | null): void => {
    if (value !== null) edit({ [key]: roundMm(value) });
  };

  const save = async (): Promise<void> => {
    if (busy || !dirty) return;
    setBusy(true);
    try {
      // the height goes only when the member changed it, so an estimate stays one
      onSaved(await saveOutdoorSpot(spot.plant_id, { ...form, canopy_height_m: form.canopy_height_m === spot.canopy_height_m ? null : form.canopy_height_m }));
      haptic.success();
    } catch (error) {
      haptic.error();
      if (error instanceof ConflictError) onConflict(error.current as OutdoorSpotOut);
      else onError(validationMessage(error) ?? describeError(error));
    } finally {
      setBusy(false);
    }
  };
  useMainButton(dirty ? { text: 'Save', onClick: () => void save(), disabled: busy, loading: busy } : null);

  return (
    <form class="sheet-body" onSubmit={(event) => { event.preventDefault(); void save(); }}>
      <Choice
        label="Which way it faces"
        value={FACINGS.find((f) => Number(f.value) === form.facing_deg)?.value ?? null}
        options={FACINGS}
        onChange={(v) => edit({ facing_deg: Number(v) })}
      />
      <NumberField
        label="Or type the azimuth (degrees from north)"
        unit="°"
        step={1}
        min={0}
        max={359}
        value={form.facing_deg}
        onChange={(v) => v !== null && edit({ facing_deg: mod360(v) })}
      />
      <p class="hint">
        This is the direction the building wall faces, now {compassText(form.facing_deg)}. The building behind the plant blocks the opposite half of the horizon.
      </p>
      <NumberField label="Distance of the plant from the building wall" unit="m" step={0.05} min={0.05} value={form.distance_m} onChange={num('distance_m')} />
      <NumberField label="Canopy height" unit="m" step={0.05} min={0.05} value={form.canopy_height_m} onChange={num('canopy_height_m')} />
      {spot.height_is_estimate && form.canopy_height_m === spot.canopy_height_m && <p class="hint">about {spot.canopy_height_m} m, estimated</p>}

      <Choice
        label="Slab or balcony above"
        value={form.slab_above ? 'yes' : 'no'}
        options={YES_NO}
        onChange={(v) => edit({ slab_above: v === 'yes', slab_height_m: form.slab_height_m ?? 2.5, slab_depth_m: form.slab_depth_m ?? 1.5 })}
      />
      {form.slab_above && (
        <>
          <NumberField label="Slab depth outward from the wall" unit="m" step={0.05} min={0.05} value={form.slab_depth_m} onChange={num('slab_depth_m')} />
          <NumberField label="Slab height above the floor" unit="m" step={0.05} min={0.05} value={form.slab_height_m} onChange={num('slab_height_m')} />
        </>
      )}

      <Choice
        label="Railing"
        value={form.railing}
        options={RAILINGS}
        onChange={(railing) =>
          edit({ railing, railing_height_m: form.railing_height_m ?? 1, railing_distance_m: form.railing_distance_m ?? 1.5 })
        }
      />
      {form.railing !== 'none' && (
        <>
          <NumberField label="Railing height" unit="m" step={0.05} min={0.05} value={form.railing_height_m} onChange={num('railing_height_m')} />
          <NumberField label="Railing distance from the wall" unit="m" step={0.05} min={0.05} value={form.railing_distance_m} onChange={num('railing_distance_m')} />
        </>
      )}
      <button type="submit" class="button wide" disabled={!dirty || busy}>
        {busy ? 'Saving…' : 'Save'}
      </button>
    </form>
  );
}
