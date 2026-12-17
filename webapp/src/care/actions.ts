import { useCallback, useState } from 'preact/hooks';
import { ApiError } from '../api';
import { t } from '../i18n';
import { formatDay } from '../shell/format';
import { haptic } from '../shell/haptics';
import {
  acknowledgeAlert, claimOccurrence, completeOccurrence, logCare, logGrowth, logReading, releaseClaim,
  snoozeOccurrence, undoRecord,
} from './endpoints';
import { useAction } from './hooks';
import { CARE_NOUN, meaningText } from './labels';
import type { CareKind, CompleteOut, OccurrenceItem, PlantStateOut, RecordRef, ResponseOption } from './types';
import { write } from './writes';

/** The message a screen shows after a write. Completions that need a decision keep what the retry needs. */
export type Notice =
  | { kind: 'done'; text: string; record: RecordRef | null; hint: string | null }
  | { kind: 'resolved'; item: OccurrenceItem; out: CompleteOut }
  | { kind: 'changed'; item: OccurrenceItem; option: ResponseOption; out: CompleteOut };

export interface CareActions {
  notice: Notice | null;
  busy: boolean;
  error: string | null;
  dismiss: () => void;
  complete: (item: OccurrenceItem, option: ResponseOption) => Promise<void>;
  /** "I already watered it": the same completion with override_stale, after an advice-changed answer. */
  override: () => Promise<void>;
  /** "I watered it too": a second real watering after an already-resolved answer. */
  waterToo: () => Promise<void>;
  claim: (item: OccurrenceItem) => Promise<void>;
  release: (item: OccurrenceItem) => Promise<void>;
  snooze: (item: OccurrenceItem) => Promise<void>;
  care: (plantId: number, kind: CareKind) => Promise<void>;
  reading: (plantId: number, option: ResponseOption) => Promise<void>;
  growth: (plantId: number) => Promise<void>;
  acknowledge: (nudgeId: number) => Promise<void>;
  undo: (record: RecordRef) => Promise<void>;
}

const optionKey = (o: ResponseOption): string => [o.response, o.level ?? '', o.observation ?? ''].join(':');

/**
 * Every care write of a screen. Writes go one at a time through writes.ts; `changed` runs after each one that
 * reached the server so the screen reloads what the server now says (the screen never patches its own copy).
 */
export function useCareActions(changed: () => void): CareActions {
  const [notice, setNotice] = useState<Notice | null>(null);
  const { busy, error, run, clearError } = useAction();

  const done = useCallback(
    (text: string, record: RecordRef | null = null, hint: string | null = null): void => {
      haptic.success();
      setNotice({ kind: 'done', text, record, hint });
    },
    [],
  );

  const send = useCallback(
    async (item: OccurrenceItem, option: ResponseOption, override: boolean): Promise<void> => {
      const key = `complete:${item.occurrence_id}:${optionKey(option)}:${override ? 'override' : 'plain'}`;
      const out = await run(() =>
        write(key, (operationId) =>
          completeOccurrence(item.occurrence_id, {
            seen_care_revision: item.care_state_revision,
            response: option.response,
            check_kind: option.check_kind,
            level: option.level,
            observation: option.observation,
            operation_id: operationId,
            override_stale: override,
          }),
        ),
      );
      if (!out) return;
      if (out.outcome === 'completed') {
        done(t('care.recordedFor', { plant: item.plant.nickname, label: option.label }), out.record, out.hint ? t('care.photoHint') : null);
      } else if (out.outcome === 'already_resolved') {
        haptic.warning();
        setNotice({ kind: 'resolved', item, out });
      } else {
        haptic.warning();
        // The screen showed an older care state: from here the override carries the current revision.
        setNotice({ kind: 'changed', item: { ...item, care_state_revision: out.state.care_state_revision }, option, out });
      }
      changed();
    },
    [run, done, changed],
  );

  const complete = useCallback((item: OccurrenceItem, option: ResponseOption) => send(item, option, false), [send]);

  // "I already watered it" records a watering, whatever the tap that met the stale screen was (a "Not yet" too).
  const override = useCallback(async (): Promise<void> => {
    if (notice?.kind !== 'changed') return;
    const watered = notice.item.responses.find((o) => o.response === 'watered');
    if (watered) await send(notice.item, watered, true);
  }, [notice, send]);

  const care = useCallback(
    async (plantId: number, kind: CareKind, key = `care:${plantId}:${kind}`): Promise<void> => {
      const out = await run(() => write(key, (operationId) => logCare(plantId, kind, operationId)));
      if (!out) return;
      const noun = CARE_NOUN[kind] ?? kind;
      done(t(out.resolved_occurrence_ids.length > 0 ? 'care.recordedClosed' : 'care.recorded', { noun }), out.record);
      changed();
    },
    [run, done, changed],
  );

  const waterToo = useCallback(async (): Promise<void> => {
    if (notice?.kind === 'resolved') await care(notice.item.plant.plant_id, 'water', `care:${notice.item.occurrence_id}:water-too`);
  }, [notice, care]);

  const simple = useCallback(
    async <T,>(task: () => Promise<T>, text: ((out: T) => string) | null): Promise<void> => {
      // A refusal (409) carries no state: reload so the screen shows what the server now says.
      const out = await run(() =>
        task().catch((failure: unknown) => {
          if (failure instanceof ApiError && failure.kind === 'refused') changed();
          throw failure;
        }),
      );
      if (out === undefined) return;
      if (text) done(text(out));
      else haptic.tap();
      changed();
    },
    [run, done, changed],
  );

  return {
    notice,
    busy,
    error,
    dismiss: useCallback(() => {
      setNotice(null);
      clearError();
    }, [clearError]),
    complete,
    override,
    waterToo,
    care: (plantId, kind) => care(plantId, kind),
    claim: (item) => simple(() => write(`claim:${item.occurrence_id}`, () => claimOccurrence(item.occurrence_id)), null),
    release: (item) => simple(() => write(`release:${item.occurrence_id}`, () => releaseClaim(item.occurrence_id)), null),
    // The day comes from the server's answer: a card shown before midnight names the old day.
    snooze: (item) =>
      simple(
        () => write(`snooze:${item.occurrence_id}`, () => snoozeOccurrence(item.occurrence_id)),
        (out: PlantStateOut) => {
          const day = out.items.find((i) => i.occurrence_id === item.occurrence_id)?.snooze_to;
          return day ? t('care.snoozedTo', { day: formatDay(day) }) : t('care.snoozedTomorrow');
        },
      ),
    reading: async (plantId, option) => {
      if (!option.check_kind || !option.level) return;
      const { check_kind: checkKind, level } = option;
      const out = await run(() =>
        write(`reading:${plantId}:${checkKind}:${level}`, (operationId) => logReading(plantId, checkKind, level, operationId)),
      );
      if (!out) return;
      done(t(out.opened_watering_id !== null ? 'care.readingRecordedOpened' : 'care.readingRecorded', { meaning: meaningText(out.meaning, checkKind) }), out.record);
      changed();
    },
    growth: async (plantId) => {
      const out = await run(() => write(`growth:${plantId}`, (operationId) => logGrowth(plantId, operationId)));
      if (!out) return;
      done(t('care.recordedGrowth'), out.record);
      changed();
    },
    acknowledge: (nudgeId) => simple(() => write(`ack:${nudgeId}`, () => acknowledgeAlert(nudgeId)), null),
    undo: async (record) => {
      const out = await run(() => write(`undo:${record.kind}:${record.id}`, () => undoRecord(record)));
      if (!out) return;
      setNotice(null);
      haptic.tap();
      setNotice({ kind: 'done', text: t(out.result === 'undone' ? 'care.undone' : 'care.alreadyUndone'), record: null, hint: null });
      changed();
    },
  };
}
