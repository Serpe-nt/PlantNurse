import type { JSX } from 'preact';
import { useEffect, useMemo, useRef, useState } from 'preact/hooks';
import { ApiError, ConflictError, describeError } from '../../api/client';
import { getMe, useResource, type MeOut } from '../../api';
import { DraftStore, defaultBackends, type DraftRecord } from '../../drafts/store';
import { getRoom } from '../../editor/api';
import { commit, start, undo } from '../../editor/history';
import { RoomCanvas, type Selection } from '../../editor/RoomCanvas';
import { Choice } from '../../editor/Choice';
import { fitMessage, validationMessage } from '../../editor/messages';
import {
  adoptIds,
  draftOf,
  geometryChanged,
  isDirty,
  newWindow,
  rebase,
  type PlantDraft,
  type RoomDraft,
  type WindowDraft,
} from '../../editor/model';
import { saveEdits } from '../../editor/save';
import { PlantSheet, RoomSheet, WindowSheet } from '../../editor/sheets';
import type { RoomOut } from '../../editor/types';
import { firstProblem } from '../../editor/validate';
import { checkWindows, compassText, WALLS, wallLabel } from '../../geometry/frame';
import { hasRoute, type RouteProps } from '../../routes';
import { useMainButton } from '../../shell/buttons';
import { fmtNum, locale, lookup, t, tn } from '../../i18n';
import { haptic } from '../../shell/haptics';
import { Link } from '../../shell/router';
import { useNoVerticalSwipes } from '../../shell/swipes';
import { ListRow } from '../../ui/ListRow';
import { Sheet } from '../../ui/Sheet';
import { EmptyState, ErrorState, Loading } from '../../ui/States';
import { IDENTITY } from '../../editor/viewport';
import '../../editor/editor.css';

const isRoomDraft = (data: unknown): data is RoomDraft => {
  const d = data as Partial<RoomDraft> | null;
  return (
    typeof d === 'object' &&
    d !== null &&
    typeof d.name === 'string' &&
    typeof d.width_m === 'number' &&
    typeof d.depth_m === 'number' &&
    typeof d.height_m === 'number' &&
    typeof d.rotation_deg === 'number' &&
    Array.isArray(d.windows) &&
    Array.isArray(d.plants)
  );
};

// The light map is another screen's route (the heatmap); the link shows only while that route exists.
// Outdoor rooms never reach the code below (they show the per-plant spot list), so only indoor rooms get it.
const HEATMAP_ROUTE = '/rooms/:id/heatmap';

export function RoomEditor({ params }: RouteProps): JSX.Element {
  // Vertical swipes would close the app mid-drag: off while the editor is open, on again when it closes.
  useNoVerticalSwipes();
  const roomId = Number(params.id);
  const valid = Number.isInteger(roomId) && roomId > 0;
  const me = useResource(getMe);
  const room = useResource(() => (valid ? getRoom(roomId) : Promise.reject(new ApiError('not_found', t('err.notFound'), 404))), [roomId]);
  if (!valid) return <EmptyState title={t('ed.noRoom')} />;
  if (me.data && room.data) return <Editor key={room.data.room_id} me={me.data} initial={room.data} />;
  const failed = room.status === 'error' ? room : me.status === 'error' ? me : null;
  return (
    <main>
      {failed ? <ErrorState error={failed.error} onRetry={failed.reload} /> : <Loading />}
    </main>
  );
}

function when(iso: string, zone: string): string {
  try {
    return new Intl.DateTimeFormat(locale(), { dateStyle: 'medium', timeStyle: 'short', timeZone: zone }).format(new Date(iso));
  } catch {
    return iso;
  }
}

interface EditorProps {
  me: MeOut;
  initial: RoomOut;
}

function Editor({ me, initial }: EditorProps): JSX.Element {
  const editable = me.is_admin && initial.kind === 'indoor';
  const [base, setBase] = useState(initial);
  const [hist, setHist] = useState(() => start(draftOf(initial)));
  const [live, setLive] = useState<RoomDraft | null>(null);
  const liveRef = useRef<RoomDraft | null>(null); // the drag's latest room, readable by the pointer-up that ends it
  const [view, setView] = useState(IDENTITY);
  const [selection, setSelection] = useState<Selection>(null);
  const [roomSheet, setRoomSheet] = useState(false);
  const [addSheet, setAddSheet] = useState(false);
  const [busy, setBusy] = useState(false);
  const saving = useRef(false); // read by handlers made before the save began
  const [notice, setNotice] = useState<{ error: boolean; text: string } | null>(null);
  const [conflict, setConflict] = useState<RoomOut | null>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const [restore, setRestore] = useState<DraftRecord<RoomDraft> | null>(null);
  const [draftsReady, setDraftsReady] = useState(!editable);
  const store = useMemo(
    () => new DraftStore<RoomDraft>(defaultBackends(), me.member.member_id, initial.room_id, isRoomDraft),
    [me.member.member_id, initial.room_id],
  );

  const draft = live ?? hist.present;
  const dirty = isDirty(draft, base);
  const problem = firstProblem(draft);
  // While a save is in flight the screen is read-only: its result replaces the draft, so an edit made now would vanish.
  const change = (next: RoomDraft, tag?: string): void => {
    if (!saving.current) setHist((h) => commit(h, next, tag ?? null));
  };

  // On opening: is there an unsaved draft of this room from an earlier session?
  useEffect(() => {
    if (!editable) return;
    let live = true;
    void store.latest().then((record) => {
      if (!live) return;
      if (record && isDirty(record.data, initial)) setRestore(record);
      else {
        if (record) void store.clear();
        setDraftsReady(true);
      }
    });
    return () => {
      live = false;
    };
  }, [store, editable, initial]);

  // Every change is written to storage, except while the restore question is open: the stored draft
  // is what that question is about.
  useEffect(() => {
    if (!draftsReady || !editable) return; // a member who cannot edit must not erase a draft made as admin
    if (isDirty(hist.present, base)) void store.save(base.revision, hist.present, base.windows.map((w) => w.window_id));
    else void store.clear();
  }, [hist.present, base, draftsReady, editable, store]);

  const doRestore = (): void => {
    if (!restore) return;
    // A draft stored before the ids were kept has no list: then nothing counts as added since.
    const was = restore.base_window_ids?.map((window_id) => ({ window_id }));
    setHist(commit(start(draftOf(base)), rebase(restore.data, base, was ? { windows: was } : undefined)));
    setNotice({ error: false, text: t('ed.restored') });
    headingRef.current?.focus(); // the banner holding the focused button is about to go
    setRestore(null);
    setDraftsReady(true);
  };
  const discardDraft = (): void => {
    void store.clear();
    setRestore(null);
    setDraftsReady(true);
  };

  const save = async (): Promise<void> => {
    if (saving.current || problem || !dirty) return;
    saving.current = true;
    liveRef.current = null; // a drag in progress is dropped: the save's result replaces the draft
    setLive(null);
    setBusy(true);
    setNotice(null);
    let latest = base;
    try {
      const saved = await saveEdits(draft, base, (room) => {
        latest = room;
        setBase(room);
      });
      setBase(saved);
      setHist(start(draftOf(saved)));
      setSelection(null);
      await store.clear();
      haptic.success();
      setNotice({ error: false, text: t('out.saved') });
    } catch (error) {
      haptic.error();
      if (error instanceof ConflictError) {
        const current = error.current as RoomOut;
        // An earlier try whose answer was lost may have landed: then the room already holds these edits and
        // nobody else wrote.
        const landed = geometryChanged(draft, base) && !geometryChanged(adoptIds(draft, current), current);
        setConflict(current);
        setNotice({ error: true, text: t(landed ? 'ed.alreadySaved' : 'ed.changedByOther') });
      } else {
        // A 401 lands here too: nothing is cleared, so the draft survives until a save succeeds.
        // A step that did succeed is kept: its new windows now have ids, and a retry must send them.
        // Not an undo step, and earlier steps are fixed too: undoing back to a null id would make the next save
        // delete the window the server already holds.
        if (latest !== base) setHist((h) => ({ ...h, present: adoptIds(h.present, latest), past: h.past.map((d) => adoptIds(d, latest)) }));
        setNotice({ error: true, text: validationMessage(error) ?? describeError(error) });
      }
    } finally {
      saving.current = false;
      setBusy(false);
    }
  };

  const takeTheirs = (): void => {
    if (!conflict) return;
    setBase(conflict);
    setHist(start(draftOf(conflict)));
    void store.clear();
    setConflict(null);
    setNotice(null);
  };
  const keepMine = (): void => {
    if (!conflict) return;
    setHist((h) => commit(start(draftOf(conflict)), rebase(h.present, conflict, base)));
    setBase(conflict);
    setConflict(null);
    setNotice(null);
  };

  useMainButton(editable && dirty ? { text: t('ui.save'), onClick: () => void save(), disabled: busy || problem !== null, loading: busy } : null);

  if (initial.kind === 'outdoor') {
    return (
      <main>
        <h1>{initial.name}</h1>
        <p class="hint">{t('ed.outdoorHint')}</p>
        <div class="list">
          {draft.plants.map((p) => (
            <ListRow key={p.plant_id} title={p.nickname} subtitle={t('ed.facesCompass', { compass: compassText(initial.rotation_deg) })} href={`/plants/${p.plant_id}/outdoor`} trailing="›" />
          ))}
        </div>
        <p><Link href="/rooms" class="back-link">{t('ui.allRooms')}</Link></p>
      </main>
    );
  }

  const selectedWindow = selection?.kind === 'window' ? draft.windows.find((w) => w.key === selection.key) : undefined;
  const selectedPlant = selection?.kind === 'plant' ? draft.plants.find((p) => String(p.plant_id) === selection.key) : undefined;
  const fit = checkWindows(draft, draft.windows);
  const windowError = fit && selectedWindow && draft.windows[fit.index]?.key === selectedWindow.key ? fitMessage(fit) : null;
  const baseOf = (p: PlantDraft): number | null => {
    const before = base.plants.find((q) => q.plant.plant_id === p.plant_id);
    return before && before.height_preset === p.height_preset && before.height_is_estimate === p.height_is_estimate
      ? before.canopy_height_m
      : null;
  };

  const addWindow = (wall: WindowDraft['wall']): void => {
    const created = newWindow(draft, draft.windows, wall);
    setAddSheet(false);
    if (!created) {
      setNotice({ error: true, text: t('ed.noFreePlace', { wall }) });
      return;
    }
    change({ ...draft, windows: [...draft.windows, created] });
    setSelection({ kind: 'window', key: created.key });
  };

  return (
    <main class="editor">
      <div class="editor-header">
        <h1 ref={headingRef} tabIndex={-1}>{draft.name || t('ed.room')}</h1>
        <span class="role">{t(editable ? 'home.admin' : 'ed.viewOnly')}</span>
      </div>

      {restore && (
        <div class="banner" role="alert">
          <p>
            {t('ed.restoreQ', { when: when(restore.saved_at, me.time_zone) })}
          </p>
          {restore.start_revision !== base.revision && (
            <p>
              {t('ed.restoreStale', { from: restore.start_revision, to: base.revision })}
            </p>
          )}
          <div class="banner-buttons">
            <button type="button" class="button" onClick={doRestore}>
              {t(restore.start_revision !== base.revision ? 'ed.restoreAnyway' : 'ed.restore')}
            </button>
            <button type="button" class="button secondary" onClick={discardDraft}>
              {t('ed.discard')}
            </button>
          </div>
        </div>
      )}

      {conflict && (
        <div class="banner" role="alert">
          <p>{t('ed.conflictQ', { n: conflict.revision })}</p>
          <div class="banner-buttons">
            <button type="button" class="button" onClick={keepMine}>
              {t('ed.keepMine')}
            </button>
            <button type="button" class="button secondary" onClick={takeTheirs}>
              {t('ed.useTheirs')}
            </button>
          </div>
        </div>
      )}

      {editable && (
        <div class="toolbar">
          <button type="button" class="button secondary" disabled={hist.past.length === 0 || busy} onClick={() => setHist(undo)}>
            {t('ui.undo')}
          </button>
          <button type="button" class="button secondary" disabled={busy} onClick={() => setAddSheet(true)}>
            {t('ed.addWindow')}
          </button>
          <button type="button" class="button secondary" disabled={busy} onClick={() => setRoomSheet(true)}>
            {t('ed.roomMenu')}
          </button>
        </div>
      )}

      <RoomCanvas
        room={draft}
        editable={editable && !busy}
        selection={selection}
        onSelect={setSelection}
        onDrag={(next) => {
          if (saving.current) return; // a gesture that began before the save: its base is the pre-save draft
          liveRef.current = next;
          setLive(next);
        }}
        onDragEnd={() => {
          if (liveRef.current) change(liveRef.current);
          liveRef.current = null;
          setLive(null);
        }}
        view={view}
        onView={setView}
      />
      <p class="hint">
        {t('ed.summary', { width: fmtNum(draft.width_m), depth: fmtNum(draft.depth_m), height: fmtNum(draft.height_m), compass: compassText(draft.rotation_deg) })}
      </p>

      {problem && editable && (
        <p class="error" role="alert">
          {problem}
        </p>
      )}
      {notice && (
        <p class={notice.error ? 'error' : 'ok'} role={notice.error ? 'alert' : 'status'}>
          {notice.text}
        </p>
      )}
      {editable && (
        <button type="button" class="button wide" disabled={!dirty || busy || problem !== null} onClick={() => void save()}>
          {busy ? t('ui.saving') : t('ui.save')}
        </button>
      )}

      <h2 class="section">{tn('ed.windowsHeading', draft.windows.length)}</h2>
      <div class="list">
        {draft.windows.length === 0 && <div class="row"><span class="row-subtitle">{t('ed.noWindows')}</span></div>}
        {draft.windows.map((w) => (
          <ListRow
            key={w.key}
            title={t('ed.windowRow', { label: wallLabel(draft.rotation_deg, w.wall) })}
            subtitle={t('ed.windowSub', { width: fmtNum(w.width_m), offset: fmtNum(w.offset_m), sill: fmtNum(w.sill_m) })}
            onClick={editable ? () => setSelection({ kind: 'window', key: w.key }) : undefined}
            trailing={editable ? '›' : undefined}
          />
        ))}
      </div>

      <h2 class="section">{t('ed.plantsHeading', { plants: tn('plant.count', draft.plants.length) })}</h2>
      <div class="list">
        {draft.plants.length === 0 && <div class="row"><span class="row-subtitle">{t('ed.noPlants')}</span></div>}
        {draft.plants.map((p) => (
          <ListRow
            key={p.plant_id}
            title={p.nickname}
            subtitle={plantLine(p, p.height_preset !== 'exact' && baseOf(p) === null)}
            onClick={editable ? () => setSelection({ kind: 'plant', key: String(p.plant_id) }) : undefined}
            trailing={editable ? '›' : undefined}
          />
        ))}
      </div>
      {hasRoute(HEATMAP_ROUTE) && (
        <div class="list">
          <ListRow title={t('ed.lightMap')} subtitle={t('ed.lightMapSub')} href={`/rooms/${base.room_id}/heatmap`} trailing="›" />
        </div>
      )}
      <p><Link href="/rooms" class="back-link">{t('ui.allRooms')}</Link></p>

      {editable && roomSheet && !busy && <RoomSheet room={draft} onChange={change} onClose={() => setRoomSheet(false)} />}
      {editable && selectedWindow && !busy && (
        <WindowSheet
          room={draft}
          win={selectedWindow}
          error={windowError}
          onChange={change}
          onDelete={() => {
            change({ ...draft, windows: draft.windows.filter((w) => w.key !== selectedWindow.key) });
            setSelection(null);
          }}
          onClose={() => setSelection(null)}
        />
      )}
      {editable && selectedPlant && !busy && (
        <PlantSheet room={draft} plant={selectedPlant} savedHeight={baseOf(selectedPlant)} onChange={change} onClose={() => setSelection(null)} />
      )}
      {editable && (
        <Sheet open={addSheet && !busy} title={t('ed.addWindowTitle')} onClose={() => setAddSheet(false)}>
          <div class="sheet-body">
            <Choice
              label={t('ed.whichWall')}
              value={null}
              options={WALLS.map((wall) => ({ value: wall, label: wallLabel(draft.rotation_deg, wall) }))}
              onChange={addWindow}
            />
          </div>
        </Sheet>
      )}
    </main>
  );
}

/**
 * "x 1.00, y 2.50 m · height about 0.8 m, estimated". When the member picked a preset that is not saved
 * yet (`presetPending`) the old number would be wrong, so the line says what the sheet says.
 */
export function plantLine(p: PlantDraft, presetPending = false): string {
  const place = p.x_m === null || p.y_m === null ? t('ed.posNotSet') : t('ed.pos', { x: fmtNum(p.x_m), y: fmtNum(p.y_m) });
  const preset = lookup(`ed.heightWord.${p.height_preset}`) ?? p.height_preset;
  const height = presetPending
    ? t('ed.hPending', { preset })
    : p.height_preset === 'exact' || p.height_source === 'entered'
      ? t('ed.hExact', { n: fmtNum(p.canopy_height_m) })
      : p.height_is_estimate
        ? t('ed.hEstimate', { n: fmtNum(p.canopy_height_m) })
        : t('ed.hPreset', { preset, n: fmtNum(p.canopy_height_m) });
  const width = p.width_is_estimate ? t('ed.wEstimate', { n: fmtNum(p.canopy_width_m ?? 0.3) }) : t('ed.w', { n: fmtNum(p.canopy_width_m ?? 0) });
  return `${place} · ${height} · ${width}`;
}
