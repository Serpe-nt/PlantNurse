import type { JSX } from 'preact';
import { useEffect, useRef, useState } from 'preact/hooks';
import { ApiError, ConflictError, describeError } from '../../api/client';
import { getMe, useResource, type MeOut } from '../../api';
import { Choice } from '../../editor/Choice';
import { getOutdoorSpot, saveOutdoorSpot } from '../../editor/api';
import { validationMessage } from '../../editor/messages';
import { railings, yesNo, type Option } from '../../editor/presets';
import type { OutdoorSpotIn, OutdoorSpotOut } from '../../editor/types';
import { compassText, mod360, roundMm } from '../../geometry/frame';
import { fmtNum, t, type Key } from '../../i18n';
import type { RouteProps } from '../../routes';
import { useMainButton } from '../../shell/buttons';
import { haptic } from '../../shell/haptics';
import { Link } from '../../shell/router';
import { NumberField } from '../../ui/NumberField';
import { EmptyState, ErrorState, Loading } from '../../ui/States';
import '../../editor/editor.css';

// Eight buttons: the azimuth of the building wall's outward normal.
const facings = (): Option<string>[] =>
  (['n', 'ne', 'e', 'se', 's', 'sw', 'w', 'nw'] as const).map((point, i) => ({ value: String(i * 45), label: t(`compass.${point}` as Key) }));

export function OutdoorSpot({ params }: RouteProps): JSX.Element {
  const plantId = Number(params.id);
  const valid = Number.isInteger(plantId) && plantId > 0;
  const me = useResource(getMe);
  const spot = useResource(() => (valid ? getOutdoorSpot(plantId) : Promise.reject(new ApiError('not_found', t('err.notFound'), 404))), [plantId]);
  if (!valid) return <EmptyState title={t('out.noPlant')} />;
  const failed = spot.status === 'error' && !spot.data ? spot : me.status === 'error' && !me.data ? me : null;
  return (
    <main>
      <h1>{t('out.title')}</h1>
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
  const noticeRef = useRef<HTMLParagraphElement>(null);
  // A conflict remounts the form, which takes the focused Save button with it: the notice takes the focus.
  useEffect(() => {
    if (resets > 0) noticeRef.current?.focus();
  }, [resets]);
  return (
    <>
      <h2>{current.room_name}</h2>
      {current.shared_with.length > 0 && (
        <p class="hint">
          {t('out.shared', { names: current.shared_with.map((p) => p.nickname).join(', ') })}
        </p>
      )}
      {notice && (
        <p ref={noticeRef} tabIndex={-1} class={notice.error ? 'error' : 'ok'} role={notice.error ? 'alert' : 'status'}>
          {notice.text}
        </p>
      )}
      {me.is_admin ? (
        <SpotForm
          key={resets}
          spot={current}
          onSaved={(saved) => {
            setCurrent(saved);
            setNotice({ error: false, text: t('out.saved') });
          }}
          onConflict={(latest) => {
            setCurrent(latest);
            setResets((n) => n + 1);
            setNotice({ error: true, text: t('out.conflict') });
          }}
          onError={(text) => setNotice({ error: true, text })}
        />
      ) : (
        <SpotFacts spot={current} />
      )}
      <p>
        <Link href="/rooms" class="back-link">{t('ui.allRooms')}</Link>
      </p>
    </>
  );
}

const railingLabel = (railing: string): string => railings().find((r) => r.value === railing)?.label ?? railing;

function SpotFacts({ spot }: { spot: OutdoorSpotOut }): JSX.Element {
  return (
    <dl class="facts">
      <dt>{t('out.faces')}</dt>
      <dd>{compassText(spot.facing_deg)}</dd>
      <dt>{t('out.distance')}</dt>
      <dd>{t('out.m', { n: fmtNum(spot.distance_m) })}</dd>
      <dt>{t('out.canopy')}</dt>
      <dd>{t(spot.height_is_estimate ? 'out.aboutEst' : 'out.m', { n: fmtNum(spot.canopy_height_m) })}</dd>
      <dt>{t('out.slab')}</dt>
      <dd>{spot.slab_above ? t('out.slabYes', { depth: fmtNum(spot.slab_depth_m), height: fmtNum(spot.slab_height_m) }) : t('ui.no')}</dd>
      <dt>{t('out.railing')}</dt>
      <dd>
        {railingLabel(spot.railing)}
        {spot.railing !== 'none' && t('out.railingDetail', { height: fmtNum(spot.railing_height_m), distance: fmtNum(spot.railing_distance_m) })}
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
  useMainButton(dirty ? { text: t('ui.save'), onClick: () => void save(), disabled: busy, loading: busy } : null);

  return (
    <form class="sheet-body" onSubmit={(event) => { event.preventDefault(); void save(); }}>
      <Choice
        label={t('out.facing')}
        value={facings().find((f) => Number(f.value) === form.facing_deg)?.value ?? null}
        options={facings()}
        onChange={(v) => edit({ facing_deg: Number(v) })}
      />
      <NumberField
        label={t('out.azimuth')}
        unit="°"
        step={1}
        min={0}
        max={359}
        value={form.facing_deg}
        onChange={(v) => v !== null && edit({ facing_deg: mod360(v) })}
      />
      <p class="hint">
        {t('out.facingHint', { compass: compassText(form.facing_deg) })}
      </p>
      <NumberField label={t('out.plantDistance')} unit={t('unit.m')} step={0.05} min={0.05} value={form.distance_m} onChange={num('distance_m')} />
      <NumberField label={t('out.canopy')} unit={t('unit.m')} step={0.05} min={0.05} value={form.canopy_height_m} onChange={num('canopy_height_m')} />
      {spot.height_is_estimate && form.canopy_height_m === spot.canopy_height_m && <p class="hint">{t('out.aboutEst', { n: fmtNum(spot.canopy_height_m) })}</p>}

      <Choice
        label={t('out.slab')}
        value={form.slab_above ? 'yes' : 'no'}
        options={yesNo()}
        onChange={(v) => edit({ slab_above: v === 'yes', slab_height_m: form.slab_height_m ?? 2.5, slab_depth_m: form.slab_depth_m ?? 1.5 })}
      />
      {form.slab_above && (
        <>
          <NumberField label={t('out.slabDepth')} unit={t('unit.m')} step={0.05} min={0.05} value={form.slab_depth_m} onChange={num('slab_depth_m')} />
          <NumberField label={t('out.slabHeight')} unit={t('unit.m')} step={0.05} min={0.05} value={form.slab_height_m} onChange={num('slab_height_m')} />
        </>
      )}

      <Choice
        label={t('out.railing')}
        value={form.railing}
        options={railings()}
        onChange={(railing) =>
          edit({ railing, railing_height_m: form.railing_height_m ?? 1, railing_distance_m: form.railing_distance_m ?? 1.5 })
        }
      />
      {form.railing !== 'none' && (
        <>
          <NumberField label={t('out.railingHeight')} unit={t('unit.m')} step={0.05} min={0.05} value={form.railing_height_m} onChange={num('railing_height_m')} />
          <NumberField label={t('out.railingDistance')} unit={t('unit.m')} step={0.05} min={0.05} value={form.railing_distance_m} onChange={num('railing_distance_m')} />
        </>
      )}
      <button type="submit" class="button wide" disabled={!dirty || busy}>
        {busy ? t('ui.saving') : t('ui.save')}
      </button>
    </form>
  );
}
