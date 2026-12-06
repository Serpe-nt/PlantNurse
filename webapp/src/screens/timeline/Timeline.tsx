import type { JSX } from 'preact';
import { useEffect, useRef, useState } from 'preact/hooks';
import { getMe, useImage, useResource } from '../../api';
import { getTimeline } from '../../care/endpoints';
import { CARE_PAST, STATUS_LABEL } from '../../care/labels';
import { formatWhen } from '../../care/time';
import type { TimelineCare, TimelineOut, TimelinePhoto, TimelineStatus } from '../../care/types';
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
      {image.url ? <img src={image.url} alt={`Photo from ${formatInstantDay(photo.happened_at, timeZone)}`} /> : <span class="thumb-empty">{image.failed ? 'Unavailable' : ''}</span>}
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
    <section class="card compare" aria-label="Compare two photos">
      <div class="compare-stage">
        {a.url && <img src={a.url} alt={`Before: ${formatInstantDay(before.happened_at, timeZone)}`} />}
        {b.url && <img class="compare-after" style={{ clipPath: `inset(0 ${100 - reveal}% 0 0)` }} src={b.url} alt={`After: ${formatInstantDay(after.happened_at, timeZone)}`} />}
        {!(a.url && b.url) && <span class="state-hint">{a.failed || b.failed ? 'A photo is unavailable.' : 'Loading photos…'}</span>}
      </div>
      <input type="range" min={0} max={100} value={reveal} aria-label="Slide between the earlier and the later photo" onInput={(e) => setReveal(Number(e.currentTarget.value))} />
      <p class="hint compare-labels">
        <span>Before: {formatInstantDay(before.happened_at, timeZone)}</span>
        <span>After: {formatInstantDay(after.happened_at, timeZone)}</span>
      </p>
    </section>
  );
}

const PATTERN = { healthy: 'seg-healthy', stressed: 'seg-stressed', critical: 'seg-critical' } as const;

function Ribbon({ items, timeZone }: { items: TimelineOut['items']; timeZone: string | undefined }): JSX.Element {
  const segments = statusSegments(items, Date.now());
  if (segments.length === 0) return <p class="hint">No status changes recorded yet.</p>;
  return (
    <ol class="ribbon" aria-label="Status over time">
      {segments.map((s) => (
        <li key={s.from} class={'seg ' + PATTERN[s.status]} style={{ flexGrow: Math.max(1, Math.round(s.days)) }}>
          <strong>{STATUS_LABEL[s.status]}</strong>
          <span>{formatWhen(s.from, timeZone).split(' ').slice(0, 3).join(' ')}</span>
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
        Status {item.old_status ? `${STATUS_LABEL[item.old_status]} to ` : 'set to '}
        {STATUS_LABEL[item.new_status]}
        {item.reason ? `: ${item.reason}` : ''}
        {item.member ? ` · ${item.member.display_name}` : ''}
        <span class="hint"> · {when}</span>
      </li>
    );
  }
  const e = item.entry;
  return (
    <li>
      {CARE_PAST[e.kind] ?? e.kind.replace(/_/g, ' ')} · {e.member.display_name}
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
      {data.truncated && <p class="hint">Showing the newest 1000 entries.</p>}
      <h2 class="section">Status</h2>
      <Ribbon items={data.items} timeZone={timeZone} />
      <h2 class="section">Photos</h2>
      {photos.length === 0 ? (
        <EmptyState title="No photos yet" hint="Send a photo of the plant to the bot in the chat." />
      ) : (
        <>
          <div class="strip-photos" ref={strip}>
            {photos.map((p) => (
              <Thumb
                key={p.attachment_id}
                photo={p}
                picked={picked.includes(p.attachment_id)}
                label={chosen[0] === p ? 'Before' : chosen[1] === p ? 'After' : null}
                timeZone={timeZone}
                onPick={() => setPicked(togglePick(picked, p.attachment_id))}
              />
            ))}
          </div>
          {chosen.length === 2 && chosen[0] && chosen[1] ? (
            <Compare before={chosen[0]} after={chosen[1]} timeZone={timeZone} />
          ) : (
            photos.length > 1 && <p class="hint">Tap two photos to compare them.</p>
          )}
        </>
      )}
      <h2 class="section">What happened</h2>
      {events.length === 0 ? <p class="hint">Nothing recorded yet.</p> : (
        <ul class="events">
          {events.map((item) => (
            <Event key={item.type + item.happened_at + (item.type === 'care' ? item.entry.record.id : '')} item={item} timeZone={timeZone} />
          ))}
        </ul>
      )}
      <p>
        <Link href={`/plants/${plantId}`} class="link-row">Back to the plant</Link>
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
      <h1>Timeline</h1>
      {timeline.status === 'loading' && !timeline.data && <Loading />}
      {timeline.status === 'error' && <ErrorState error={timeline.error} onRetry={timeline.reload} />}
      {timeline.data && <View data={timeline.data} timeZone={me.data?.time_zone} plantId={plantId} />}
    </main>
  );
}
