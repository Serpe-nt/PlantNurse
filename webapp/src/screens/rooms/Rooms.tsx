import type { JSX } from 'preact';
import { getRooms } from '../../editor/api';
import { compassText } from '../../geometry/frame';
import { t, tn } from '../../i18n';
import { Link } from '../../shell/router';
import { useResource } from '../../api';
import { ListRow } from '../../ui/ListRow';
import { EmptyState, ErrorState, Loading } from '../../ui/States';
import '../../editor/editor.css';

export function Rooms(): JSX.Element {
  const rooms = useResource(getRooms);
  const list = rooms.data?.rooms ?? [];
  const indoor = list.filter((r) => r.kind !== 'outdoor');
  const outdoor = list.filter((r) => r.kind === 'outdoor' && r.plants.length > 0);
  return (
    <main>
      <h1>{t('rooms.title')}</h1>
      {rooms.status === 'loading' && !rooms.data && <Loading />}
      {rooms.status === 'error' && <ErrorState error={rooms.error} onRetry={rooms.reload} />}
      {rooms.data && list.length === 0 && (
        <EmptyState title={t('rooms.none')} hint={t('rooms.noneHint')} />
      )}
      {indoor.length > 0 && (
        <div class="list">
          {indoor.map((room) => (
            <ListRow
              key={room.room_id}
              title={room.name}
              subtitle={t('rooms.sub', { plants: tn('plant.count', room.plant_count), compass: compassText(room.rotation_deg) })}
              href={`/rooms/${room.room_id}`}
              trailing="›"
            />
          ))}
        </div>
      )}
      {outdoor.length > 0 && (
        <>
          <h2 class="section">{t('rooms.outdoor')}</h2>
          <div class="list">
            {outdoor.flatMap((room) =>
              room.plants.map((plant) => (
                <ListRow
                  key={plant.plant_id}
                  title={plant.nickname}
                  subtitle={t('rooms.outdoorSub', { room: room.name, compass: compassText(room.rotation_deg) })}
                  href={`/plants/${plant.plant_id}/outdoor`}
                  trailing="›"
                />
              )),
            )}
          </div>
        </>
      )}
      <p>
        <Link href="/" class="back-link">{t('ui.home')}</Link>
      </p>
    </main>
  );
}
