import type { JSX } from 'preact';
import { useEffect, useRef, useState } from 'preact/hooks';
import { getMe, useImage, useResource } from '../../api';
import { getPlantDetail, getTimeline } from '../../care/endpoints';
import { CARE_PAST, STATUS_LABEL } from '../../care/labels';
import { formatWhen, formatWhenDay } from '../../care/time';
import type { TimelineCare, TimelineOut, TimelinePhoto, TimelineStatus } from '../../care/types';
import { t } from '../../i18n';
import { formatInstantDay } from '../../shell/format';
import { Link } from '../../shell/router';
import { EmptyState, ErrorState, Loading } from '../../ui/States';
import { statusSegments, togglePick } from './ribbon';
import '../../care/care.css';
import './timeline.css';

/** True once the element is on (or near) the screen; without IntersectionObserver it is always true. */
function useInView(): [preact.RefObject<HTMLButtonElement | null>, boolean] {
  const ref = useRef<HTMLButtonElement>(null);
  const [seen, setSeen] = useState(typeof IntersectionObserver === 'undefined');
  useEffect(() => {
    const el = ref.current;
    if (seen || !el) return undefined;
    const observer = new IntersectionObserver((entries) => entries.some((e) => e.isIntersecting) && setSeen(true), { rootMargin: '120px' });
    observer.observe(el);
    return () => observer.disconnect();
  }, [seen]);
  return [ref, seen];
}

function Thumb({ photo, picked, label, timeZone, onPick }: { photo: TimelinePhoto; picked: boolean; label: string | null; timeZone: string | undefined; onPick: () => void }): JSX.Element {
  const [ref, seen] = useInView();
  const image = useImage(seen ? photo.attachment_id : null, 'thumbnail');
  return (
    <button type="button" class="thumb" aria-pressed={picked} ref={ref} onClick={onPick}>
      {image.url ? <img src={image.url} alt={t('tl.photoFrom', { day: formatInstantDay(photo.happened_at, timeZone) })} /> : <span class="thumb-empty">{image.failed ? t('tl.unavailable') : ''}</span>}
      <span class="thumb-date">{formatInstantDay(photo.happened_at, timeZone)}</span>
      {label && <span class="thumb-label">{label}</span>}
    </button>
  );
}

function Compare({ before, after, timeZone }: { before: TimelinePhoto; after: TimelinePhoto; timeZone: string | undefined }): JSX.Element {
  const [reveal, setReveal] = useState(50);
  const a = useImage(before.attachment_id, '1568');
  const b = useImage(after.attachment_id, '1568');
  return (
    <section class="card compare" aria-label={t('tl.compare')}>
      <div class="compare-stage">
        {a.url && <img src={a.url} alt={t('tl.beforeAlt', { day: formatInstantDay(before.happened_at, timeZone) })} />}
        {b.url && <img class="compare-after" style={{ clipPath: `inset(0 ${100 - reveal}% 0 0)` }} src={b.url} alt={t('tl.afterAlt', { day: formatInstantDay(after.happened_at, timeZone) })} />}
        {!(a.url && b.url) && <span class="state-hint">{t(a.failed || b.failed ? 'tl.photoUnavailable' : 'tl.loadingPhotos')}</span>}
      </div>
      <input type="range" min={0} max={100} value={reveal} aria-label={t('tl.slider')} onInput={(e) => setReveal(Number(e.currentTarget.value))} />
      <p class="hint compare-labels">
        <span>{t('tl.beforeAlt', { day: formatInstantDay(before.happened_at, timeZone) })}</span>
        <span>{t('tl.afterAlt', { day: formatInstantDay(after.happened_at, timeZone) })}</span>
      </p>
    </section>
  );
}

const PATTERN = { healthy: 'seg-healthy', stressed: 'seg-stressed', critical: 'seg-critical' } as const;

/** The newest-1000 window can hold no status change; the plant's current status still belongs on the ribbon. */
function CurrentStatus({ plantId }: { plantId: number }): JSX.Element {
  const detail = useResource(() => getPlantDetail(plantId), [plantId]);
  const status = detail.data?.facts.plant.status;
  if (!status) return <p class="hint">{t('tl.noStatus')}</p>;
  return (
    <>
      <ol class="ribbon" aria-label={t('tl.statusOver')}>
        <li class={'seg ' + PATTERN[status]}>
          <strong>{STATUS_LABEL[status]}</strong>
        </li>
      </ol>
      <p class="hint">{t('tl.statusEarlier')}</p>
    </>
  );
}

function Ribbon({ items, truncated, plantId, timeZone }: { items: TimelineOut['items']; truncated: boolean; plantId: number; timeZone: string | undefined }): JSX.Element {
  const segments = statusSegments(items, Date.now());
  if (segments.length === 0) return truncated ? <CurrentStatus plantId={plantId} /> : <p class="hint">{t('tl.noStatus')}</p>;
  return (
    <ol class="ribbon" aria-label={t('tl.statusOver')}>
      {segments.map((s) => (
        <li key={s.from} class={'seg ' + PATTERN[s.status]} style={{ flexGrow: Math.max(1, Math.round(s.days)) }}>
          <strong>{STATUS_LABEL[s.status]}</strong>
          <span>{formatWhenDay(s.from, timeZone)}</span>
        </li>
      ))}
    </ol>
  );
}

function Event({ item, timeZone }: { item: TimelineStatus | TimelineCare; timeZone: string | undefined }): JSX.Element {
  const when = formatWhen(item.happened_at, timeZone);
  if (item.type === 'status') {
    return (
      <li>
        {item.old_status
          ? t('tl.statusChange', { old: STATUS_LABEL[item.old_status], new: STATUS_LABEL[item.new_status] })
          : t('tl.statusSet', { new: STATUS_LABEL[item.new_status] })}
        {item.reason ? `: ${item.reason}` : ''}
        {item.member ? ` · ${item.member.display_name}` : ''}
        <span class="hint"> · {when}</span>
      </li>
    );
  }
  const e = item.entry;
  const what = CARE_PAST[e.kind] ?? e.kind.replace(/_/g, ' ');
  // A reported (approximate) time is a guess: day only, no member, labelled as reported.
  if (e.approximate) return <li>{t('tl.careReported', { what, day: formatWhenDay(item.happened_at, timeZone) })}</li>;
  return (
    <li>
      {what} · {e.member.display_name}
      <span class="hint"> · {when}</span>
    </li>
  );
}

function View({ data, timeZone, plantId }: { data: TimelineOut; timeZone: string | undefined; plantId: number }): JSX.Element {
  const [picked, setPicked] = useState<number[]>([]);
  const photos = data.items.filter((i): i is TimelinePhoto => i.type === 'photo');
  const events = data.items.filter((i): i is TimelineStatus | TimelineCare => i.type !== 'photo').reverse();
  const chosen = photos.filter((p) => picked.includes(p.attachment_id)).sort((a, b) => Date.parse(a.happened_at) - Date.parse(b.happened_at));
  const strip = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (strip.current) strip.current.scrollLeft = strip.current.scrollWidth; // the newest photo is in view
  }, [photos.length]);
  return (
    <>
      {data.truncated && <p class="hint">{t('tl.truncated')}</p>}
      <h2 class="section">{t('tl.status')}</h2>
      <Ribbon items={data.items} truncated={data.truncated} plantId={plantId} timeZone={timeZone} />
      <h2 class="section">{t('tl.photos')}</h2>
      {photos.length === 0 ? (
        <EmptyState title={t('tl.noPhotos')} hint={t('tl.noPhotosHint')} />
      ) : (
        <>
          <div class="strip-photos" ref={strip}>
            {photos.map((p) => (
              <Thumb
                key={p.attachment_id}
                photo={p}
                picked={picked.includes(p.attachment_id)}
                label={chosen.length < 2 ? null : chosen[0] === p ? t('tl.before') : chosen[1] === p ? t('tl.after') : null}
                timeZone={timeZone}
                onPick={() => setPicked(togglePick(picked, p.attachment_id))}
              />
            ))}
          </div>
          {chosen.length === 2 && chosen[0] && chosen[1] ? (
            <Compare before={chosen[0]} after={chosen[1]} timeZone={timeZone} />
          ) : (
            photos.length > 1 && <p class="hint">{t('tl.tapTwo')}</p>
          )}
        </>
      )}
      <h2 class="section">{t('tl.whatHappened')}</h2>
      {events.length === 0 ? <p class="hint">{t('ui.nothingRecorded')}</p> : (
        <ul class="events">
          {events.map((item) => (
            <Event key={item.type + item.happened_at + (item.type === 'care' ? item.entry.record.id : '')} item={item} timeZone={timeZone} />
          ))}
        </ul>
      )}
      <p>
        <Link href={`/plants/${plantId}`} class="link-row">{t('ui.backToPlant')}</Link>
      </p>
    </>
  );
}

export function Timeline({ params }: { params: Record<string, string> }): JSX.Element {
  const plantId = Number(params['id']);
  const me = useResource(getMe);
  const timeline = useResource(() => getTimeline(plantId), [plantId]);
  return (
    <main>
      <h1>{t('tl.title')}</h1>
      {timeline.status === 'loading' && !timeline.data && <Loading />}
      {timeline.status === 'error' && <ErrorState error={timeline.error} onRetry={timeline.reload} />}
      {timeline.data && <View data={timeline.data} timeZone={me.data?.time_zone} plantId={plantId} />}
    </main>
  );
}
